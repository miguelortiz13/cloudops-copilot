terraform {
  required_version = ">= 1.5.0"

  # Configuracion parcial: los datos de la cuenta del estado se pasan en
  # `terraform init -backend-config=backend.hcl` (ver backend.hcl.example).
  backend "azurerm" {}

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.8"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.10"
    }
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.13"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  # Los proveedores de recursos se registran aparte (scripts/bootstrap-state.sh):
  # registrar todos en cada plan exige permisos amplios y no aporta nada aqui.
  resource_provider_registrations = "none"
}

provider "azuread" {}

provider "azapi" {
  subscription_id = var.subscription_id
}

data "azurerm_client_config" "current" {}
data "azuread_client_config" "current" {}

locals {
  # Nombres derivados de un prefijo y el ambiente: cloudops-dev -> ca-cloudops-dev.
  base = "${var.name_prefix}-${var.environment}"
  # Las cuentas de almacenamiento solo admiten minusculas y digitos (3-24).
  storage_name = substr(replace("st${var.name_prefix}${var.environment}data", "/[^a-z0-9]/", ""), 0, 24)

  tags = merge(var.tags, {
    Environment = var.environment
    Project     = var.name_prefix
    ManagedBy   = "Terraform"
  })

  data_mount_path = "/data"
  data_share      = "cloudops-data"
  gemini_enabled  = nonsensitive(var.gemini_api_key != "")
  notify_enabled  = nonsensitive(var.notify_webhook_url != "")
  # Los canales por área solo salen si hay canal general (el motor de avisos parte de ese envío).
  area_notify_enabled = local.notify_enabled && nonsensitive(length(var.notify_area_webhooks) > 0)
  area_notify_secret  = local.area_notify_enabled ? { "notify-area-webhooks" = jsonencode(var.notify_area_webhooks) } : {}
  area_notify_env     = local.area_notify_enabled ? { NOTIFY_AREA_WEBHOOKS = "notify-area-webhooks" } : {}
  github_enabled      = nonsensitive(var.github_app_private_key != "")

  # Cuentas de estados de Terraform a escanear: "cuenta/contenedor".
  tfstate_sources = join(",", [for s in var.tfstate_sources : "${element(split("/", s.storage_account_id), 8)}/${s.container}"])
}

# Módulos estándar de terraform-modules-iac. Los nombres se conservan (no se usa
# el módulo naming) para no recrear lo que ya está desplegado; moved.tf traslada
# el estado a las direcciones nuevas.

# ---------------------------------------------------------------------------
# Grupo de recursos
# ---------------------------------------------------------------------------
module "rg" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/resource-group?ref=v0.6.1"

  name     = "rg-${local.base}"
  location = var.location
  tags     = local.tags
}

# ---------------------------------------------------------------------------
# Identidad de la plataforma: solo lectura, sin secretos
# ---------------------------------------------------------------------------
module "api_identity" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/user-assigned-identity?ref=v0.4.0"

  name                = "id-${local.base}"
  resource_group_name = module.rg.name
  location            = module.rg.location
  tags                = local.tags
}

# Los permisos de lectura se declaran aparte del módulo: sus claves salen de
# terraform.tfvars y son lo que la plataforma observa, no parte de la identidad.

# Reader sobre cada suscripcion observada: inventario, SecOps y costos con
# alcance de suscripcion.
resource "azurerm_role_assignment" "reader" {
  for_each             = toset(var.observed_subscription_ids)
  scope                = "/subscriptions/${each.value}"
  role_definition_name = "Reader"
  principal_id         = module.api_identity.principal_id
}

# Reader heredado por cada suscripción del grupo de administración, incluidas
# las que se creen después: la plataforma las descubre sola.
resource "azurerm_role_assignment" "reader_management_group" {
  for_each             = toset(var.observed_management_group_ids)
  scope                = "/providers/Microsoft.Management/managementGroups/${each.value}"
  role_definition_name = "Reader"
  principal_id         = module.api_identity.principal_id
}

# Lectura de los estados de Terraform para medir la cobertura real de IaC.
resource "azurerm_role_assignment" "tfstate_reader" {
  for_each             = { for s in var.tfstate_sources : s.storage_account_id => s }
  scope                = each.key
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = module.api_identity.principal_id
}

# ---------------------------------------------------------------------------
# Almacenamiento persistente (cache de costos, historico de KPIs, Excel)
# ---------------------------------------------------------------------------
module "storage" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/storage-account?ref=v0.4.0"

  name                = local.storage_name
  resource_group_name = module.rg.name
  location            = module.rg.location
  tags                = local.tags

  # Container Apps monta el File Share con la clave de la cuenta.
  shared_access_key_enabled = true
  file_shares               = { (local.data_share) = 1 }
  # Con red privada, solo por endpoint privado (privado.tf).
  public_network_access_enabled = !local.privado
  # Un contenedor por clúster de Kubernetes (kubernetes.tf) y los de la bóveda de evidencia (continuidad.tf).
  containers = concat([for c in var.kubernetes_clusters : "k8s-${c}"], keys(local.evidencia))
}

# ---------------------------------------------------------------------------
# API en Container Apps (consumo, escala a cero)
# ---------------------------------------------------------------------------
# Sin Log Analytics: los logs se consultan en vivo con
# `az containerapp logs show`. Conectar un workspace es opcional y tiene costo.
# Logs de consola de la API y los jobs. Sin esto no queda registro de ninguna ejecución (no se pudo investigar el
# job que no corrió el 17-nov ni un fallo de costos). Tope diario de 0,1 GB y 30 días: entra en los 5 GB gratis al mes.
resource "azurerm_log_analytics_workspace" "logs" {
  name                = "log-${local.base}"
  resource_group_name = module.rg.name
  location            = module.rg.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.1
  tags                = local.tags
}

module "cae" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/container-app-environment?ref=v0.6.1"

  name                       = "cae-${local.base}"
  resource_group_name        = module.rg.name
  location                   = module.rg.location
  tags                       = local.tags
  log_analytics_workspace_id = azurerm_log_analytics_workspace.logs.id

  storages            = { (local.data_share) = { account_name = module.storage.name, share_name = local.data_share } }
  storage_access_keys = { (local.data_share) = module.storage.primary_access_key }

  # Con red privada (plan 15, A7): entorno interno en la VNet. Private Link de Front Door exige workload profiles; el de
  # consumo no tiene cargo fijo.
  infrastructure_subnet_id       = local.privado ? azurerm_subnet.cae[0].id : null
  internal_load_balancer_enabled = local.privado
  workload_profiles              = local.privado ? [{ name = "Consumption", workload_profile_type = "Consumption" }] : []
}

module "api" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/container-app?ref=v0.6.1"

  name                         = "ca-${local.base}-api"
  resource_group_name          = module.rg.name
  container_app_environment_id = local.cae_id
  workload_profile_name        = local.workload_profile
  tags                         = local.tags

  # Por defecto 0 replicas en reposo: sin trafico no hay costo (la primera peticion tarda unos segundos).
  # Con varias (plan 15, A1) el estado que comparten ya vive en la base o en un archivo por replica.
  image        = var.api_image
  min_replicas = var.api_min_replicas
  max_replicas = var.api_max_replicas
  identity_ids = [module.api_identity.id]
  ingress      = { target_port = 8000 }
  volumes      = { (local.data_share) = local.data_mount_path }

  # Sin clave, el chat y el generador de IaC usan el motor de reglas.
  # Credenciales como secretos: la clave del modelo, el webhook (reportes de incidentes) y el
  # token con que Alertmanager se autentica en /api/alerts/alertmanager.
  key_vault_secrets = local.kv_ref
  secret_env = merge(
    local.gemini_enabled ? { GEMINI_API_KEY = "gemini-api-key" } : {},
    local.notify_enabled ? { NOTIFY_WEBHOOK_URL = "notify-webhook-url" } : {},
    local.area_notify_env,
    local.github_enabled ? { GITHUB_APP_PRIVATE_KEY = "github-app-private-key" } : {},
    { ALERTS_INGEST_TOKEN = "alerts-ingest-token" },
    local.mcp_secret_env,
  )

  env = merge(local.profiles_env, local.openai_env, local.mcp_env, local.github_enabled ? { GITHUB_APP_ID = var.github_app_id } : {}, length(var.golden_paths) > 0 ? { GOLDEN_PATHS = jsonencode(var.golden_paths) } : {}, {
    AZURE_MANAGED_IDENTITY_CLIENT_ID = module.api_identity.client_id
    AZURE_SUBSCRIPTION_ID            = var.subscription_id
    APP_NAME                         = var.app_display_name
    ORG_NAME                         = var.org_name
    MANDATORY_TAGS                   = join(",", var.mandatory_tags)
    SHOWBACK_TAGS                    = join(",", var.showback_tags)
    DATA_DIR                         = local.data_mount_path
    FRONTEND_URL                     = local.frontend_url
    ALLOWED_ORIGINS                  = local.frontend_url
    TFSTATE_ACCOUNT                  = local.tfstate_sources
    AUTH_ENABLED                     = "true"
    AZURE_AD_TENANT_ID               = data.azurerm_client_config.current.tenant_id
    AZURE_AD_API_CLIENT_ID           = azuread_application.api.client_id
    # Las vistas precalculadas valen hasta que termine la siguiente
    # recoleccion: el API necesita saber a que hora corre (collector_cron).
    COLLECTOR_HOUR_UTC   = split(" ", var.collector_cron)[1]
    AUTHZ_GROUP_ADMIN    = azuread_group.role["Admin"].object_id
    AUTHZ_GROUP_OPERATOR = azuread_group.role["Operator"].object_id
    AUTHZ_GROUP_READER   = azuread_group.role["Reader"].object_id
    GEMINI_MODEL         = var.gemini_model
    DB_SERVER            = module.sql.server_fqdn
    DB_NAME              = module.sql.database_name
    # La cache de la vision general de costos la deja el recolector diario en
    # /data (paso costcache): el API no precarga al arrancar y la considera
    # vigente hasta la siguiente recoleccion (26 h).
    COST_WARM_ENABLED      = "false"
    COST_CACHE_TTL_SECONDS = "93600"
    # Presupuesto por nube: el reporte mensual descargado desde el panel lo muestra.
    MONTHLY_BUDGETS_USD = join(",", [for nube, monto in var.monthly_budgets_usd : "${nube}=${monto}"])
    # Fotos de los agentes de Kubernetes (kubernetes.tf).
    K8S_CLUSTERS         = join(",", sort(var.kubernetes_clusters))
    K8S_SNAPSHOT_ACCOUNT = module.storage.name
    # Bóveda de evidencia de continuidad (continuidad.tf).
    EVIDENCE_ACCOUNT = module.storage.name
  })
}

# ---------------------------------------------------------------------------
# Panel (Static Web App gratuita)
# ---------------------------------------------------------------------------
module "web" {
  # Con red privada el panel es un contenedor detrás de Front Door (privado.tf): el Static Web App no se crea.
  count  = local.privado ? 0 : 1
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/static-web-app?ref=v0.4.0"

  name                = "stapp-${local.base}"
  resource_group_name = module.rg.name
  location            = var.static_web_app_location
  tags                = local.tags
}
