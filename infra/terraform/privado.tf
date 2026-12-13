# ---------------------------------------------------------------------------
# Despliegue corporativo (plan 15, A7): sin endpoints públicos salvo la entrada
# ---------------------------------------------------------------------------
#
# Con private_network = true:
#   - VNet con una subred para Container Apps y otra para endpoints privados, y las zonas DNS privadas.
#   - Entorno de Container Apps INTERNO (workload profiles de consumo): API, panel y jobs sin IP pública.
#   - Entrada única: Azure Front Door Premium con WAF (reglas administradas de Microsoft y bots), conectado al
#     entorno por Private Link. /api y /mcp van al API; el resto, al panel (contenedor nginx, var.web_image).
#   - Base, storage y Azure OpenAI solo por endpoint privado (acceso público desactivado).
#
# Con private_network = false (por defecto, el laboratorio) nada de esto existe y el plan no cambia.
#
# Después del primer apply hay que APROBAR la conexión de Private Link de Front Door en el entorno (una vez):
#   az network private-endpoint-connection list --id <id del entorno interno>   → approve
#
# shortcut: el entorno interno y el acceso público de la base se resuelven aquí con recursos directos porque los módulos
# v0.4.0 no tienen esas opciones; pasarlos a terraform-modules-iac (internal_load_balancer_enabled, workload profiles,
# public_network_access_enabled en mssql) y volver a usar los módulos.

locals {
  privado = var.private_network
  zonas = local.privado ? toset(concat(["privatelink.database.windows.net", "privatelink.file.core.windows.net",
  "privatelink.blob.core.windows.net"], var.openai == null ? [] : ["privatelink.openai.azure.com"])) : toset([])
  # El entorno donde corren API, jobs y panel, y la URL del panel (y del API, misma dirección detrás de Front Door).
  cae_id       = local.privado ? azurerm_container_app_environment.privado[0].id : module.cae.id
  frontend_url = local.privado ? "https://${azurerm_cdn_frontdoor_endpoint.this[0].host_name}" : module.web[0].url
}

resource "azurerm_virtual_network" "this" {
  count               = local.privado ? 1 : 0
  name                = "vnet-${local.base}"
  resource_group_name = module.rg.name
  location            = module.rg.location
  address_space       = [var.vnet_address_space]
  tags                = local.tags
}

resource "azurerm_subnet" "cae" {
  count                = local.privado ? 1 : 0
  name                 = "snet-cae"
  resource_group_name  = module.rg.name
  virtual_network_name = azurerm_virtual_network.this[0].name
  address_prefixes     = [cidrsubnet(var.vnet_address_space, 7, 0)] # /23 en un /16

  delegation {
    name = "container-apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_subnet" "endpoints" {
  count                = local.privado ? 1 : 0
  name                 = "snet-endpoints"
  resource_group_name  = module.rg.name
  virtual_network_name = azurerm_virtual_network.this[0].name
  address_prefixes     = [cidrsubnet(var.vnet_address_space, 8, 2)] # /24
}

resource "azurerm_private_dns_zone" "this" {
  for_each            = local.zonas
  name                = each.key
  resource_group_name = module.rg.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each            = local.zonas
  name                = "vnet-${local.base}"
  private_dns_zone_id = azurerm_private_dns_zone.this[each.key].id
  virtual_network_id  = azurerm_virtual_network.this[0].id
  tags                = local.tags
}

locals {
  # destino => (recurso, subrecurso, zona DNS)
  endpoints = local.privado ? merge({
    sql  = { id = module.sql.server_id, sub = "sqlServer", zona = "privatelink.database.windows.net" }
    file = { id = module.storage.id, sub = "file", zona = "privatelink.file.core.windows.net" }
    blob = { id = module.storage.id, sub = "blob", zona = "privatelink.blob.core.windows.net" }
  }, var.openai == null ? {} : { openai = { id = azurerm_cognitive_account.openai[0].id, sub = "account", zona = "privatelink.openai.azure.com" } }) : {}
}

resource "azurerm_private_endpoint" "this" {
  for_each            = local.endpoints
  name                = "pe-${local.base}-${each.key}"
  resource_group_name = module.rg.name
  location            = module.rg.location
  subnet_id           = azurerm_subnet.endpoints[0].id
  tags                = local.tags

  private_service_connection {
    name                           = "psc-${each.key}"
    private_connection_resource_id = each.value.id
    subresource_names              = [each.value.sub]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "dns"
    private_dns_zone_ids = [azurerm_private_dns_zone.this[each.value.zona].id]
  }
}

# El módulo de la base no expone el acceso público: se apaga sobre el servidor (ver shortcut arriba).
resource "azapi_update_resource" "sql_sin_acceso_publico" {
  count       = local.privado ? 1 : 0
  type        = "Microsoft.Sql/servers@2023-08-01"
  resource_id = module.sql.server_id
  body        = { properties = { publicNetworkAccess = "Disabled" } }
  depends_on  = [azurerm_private_endpoint.this]
}

resource "azurerm_container_app_environment" "privado" {
  count                          = local.privado ? 1 : 0
  name                           = "cae-${local.base}-interno"
  resource_group_name            = module.rg.name
  location                       = module.rg.location
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.logs.id
  logs_destination               = "log-analytics"
  infrastructure_subnet_id       = azurerm_subnet.cae[0].id
  internal_load_balancer_enabled = true
  tags                           = local.tags

  # Private Link de Front Door exige un entorno con workload profiles; el de consumo no tiene cargo fijo.
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "azurerm_container_app_environment_storage" "privado" {
  count                        = local.privado ? 1 : 0
  name                         = local.data_share
  container_app_environment_id = azurerm_container_app_environment.privado[0].id
  account_name                 = module.storage.name
  share_name                   = local.data_share
  access_key                   = module.storage.primary_access_key
  access_mode                  = "ReadWrite"
}

# El panel como contenedor (nginx) en el entorno interno: el Static Web App sería un endpoint público más.
module "panel" {
  count  = local.privado ? 1 : 0
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/container-app?ref=v0.4.0"

  name                         = "ca-${local.base}-panel"
  resource_group_name          = module.rg.name
  container_app_environment_id = local.cae_id
  tags                         = local.tags
  image                        = var.web_image
  min_replicas                 = var.api_min_replicas
  max_replicas                 = var.api_max_replicas
  ingress                      = { target_port = 80 }
}

# ---------------------------------------------------------------- Front Door Premium + WAF (la única entrada)

resource "azurerm_cdn_frontdoor_profile" "this" {
  count               = local.privado ? 1 : 0
  name                = "afd-${local.base}"
  resource_group_name = module.rg.name
  sku_name            = "Premium_AzureFrontDoor" # Private Link y reglas administradas del WAF
  tags                = local.tags
}

resource "azurerm_cdn_frontdoor_endpoint" "this" {
  count                    = local.privado ? 1 : 0
  name                     = "afd-${local.base}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id
  tags                     = local.tags
}

locals {
  # origen => (FQDN interno de la app, sonda de salud)
  origenes = local.privado ? {
    api   = { host = module.api.fqdn, sonda = "/api/inventory/health" }
    panel = { host = module.panel[0].fqdn, sonda = "/" }
  } : {}
}

resource "azurerm_cdn_frontdoor_origin_group" "this" {
  for_each                 = local.origenes
  name                     = each.key
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id

  load_balancing {}

  health_probe {
    protocol            = "Https"
    path                = each.value.sonda
    request_type        = "GET"
    interval_in_seconds = 120
  }
}

resource "azurerm_cdn_frontdoor_origin" "this" {
  for_each                       = local.origenes
  name                           = each.key
  cdn_frontdoor_origin_group_id  = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  host_name                      = each.value.host
  origin_host_header             = each.value.host
  certificate_name_check_enabled = true
  enabled                        = true

  private_link {
    target_type            = "managedEnvironments"
    location               = module.rg.location
    private_link_target_id = azurerm_container_app_environment.privado[0].id
    request_message        = "Front Door de ${var.app_display_name}"
  }
}

resource "azurerm_cdn_frontdoor_route" "this" {
  for_each                      = local.origenes
  name                          = each.key
  cdn_frontdoor_endpoint_id     = azurerm_cdn_frontdoor_endpoint.this[0].id
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  cdn_frontdoor_origin_ids      = [azurerm_cdn_frontdoor_origin.this[each.key].id]
  patterns_to_match             = each.key == "api" ? ["/api/*", "/mcp", "/mcp/*", "/openapi.json"] : ["/*"]
  supported_protocols           = ["Https"]
  https_redirect_enabled        = false # solo HTTPS: no hay HTTP que redirigir
  forwarding_protocol           = "HttpsOnly"
  link_to_default_domain        = true
}

resource "azurerm_cdn_frontdoor_firewall_policy" "this" {
  count               = local.privado ? 1 : 0
  name                = replace("waf${local.base}", "-", "")
  resource_group_name = module.rg.name
  sku_name            = "Premium_AzureFrontDoor"
  mode                = var.waf_mode
  tags                = local.tags

  managed_rule {
    type    = "Microsoft_DefaultRuleSet"
    version = "2.1"
    action  = "Block"
  }

  managed_rule {
    type    = "Microsoft_BotManagerRuleSet"
    version = "1.1"
    action  = "Block"
  }
}

resource "azurerm_cdn_frontdoor_security_policy" "this" {
  count                    = local.privado ? 1 : 0
  name                     = "waf"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.this[0].id
      association {
        patterns_to_match = ["/*"]
        domain {
          cdn_frontdoor_domain_id = azurerm_cdn_frontdoor_endpoint.this[0].id
        }
      }
    }
  }
}

# ---------------------------------------------------------------- Azure OpenAI (los datos no salen del tenant)

resource "azurerm_cognitive_account" "openai" {
  count                         = var.openai == null ? 0 : 1
  name                          = "oai-${local.base}"
  resource_group_name           = module.rg.name
  location                      = var.openai.location
  kind                          = "OpenAI"
  sku_name                      = "S0"
  custom_subdomain_name         = "oai-${local.base}"
  local_auth_enabled            = false # solo Entra ID: la identidad del API, sin claves
  public_network_access_enabled = !local.privado
  tags                          = local.tags
}

resource "azurerm_cognitive_deployment" "chat" {
  count                = var.openai == null ? 0 : 1
  name                 = var.openai.chat_model
  cognitive_account_id = azurerm_cognitive_account.openai[0].id

  model {
    format  = "OpenAI"
    name    = var.openai.chat_model
    version = var.openai.chat_version
  }

  sku {
    name     = "GlobalStandard"
    capacity = var.openai.chat_capacity
  }
}

resource "azurerm_cognitive_deployment" "embeddings" {
  count                = var.openai == null ? 0 : 1
  name                 = var.openai.embeddings_model
  cognitive_account_id = azurerm_cognitive_account.openai[0].id

  model {
    format  = "OpenAI"
    name    = var.openai.embeddings_model
    version = var.openai.embeddings_version
  }

  sku {
    name     = "Standard"
    capacity = 10
  }
}

resource "azurerm_role_assignment" "openai_user" {
  count                = var.openai == null ? 0 : 1
  scope                = azurerm_cognitive_account.openai[0].id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = module.api_identity.principal_id
}

locals {
  openai_env = var.openai == null ? {} : {
    LLM_PROVIDER                       = "azure-openai"
    AZURE_OPENAI_ENDPOINT              = azurerm_cognitive_account.openai[0].endpoint
    AZURE_OPENAI_DEPLOYMENT            = azurerm_cognitive_deployment.chat[0].name
    AZURE_OPENAI_EMBEDDINGS_DEPLOYMENT = azurerm_cognitive_deployment.embeddings[0].name
  }
}
