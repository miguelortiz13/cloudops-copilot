# ---------------------------------------------------------------------------
# Secretos en Key Vault (plan 06): el API y los jobs los leen con su identidad administrada (Key Vault Secrets User);
# en la Container App queda solo la referencia. Rotar uno: cambiar la variable y aplicar; las apps toman la versión
# nueva al reiniciar la revisión (las referencias no llevan versión).
# ---------------------------------------------------------------------------

locals {
  # Nombre global y de 24 caracteres como máximo: un sufijo estable por suscripción evita choques.
  kv_name = "kv-${local.base}-${substr(md5(var.subscription_id), 0, 4)}"
  # nombre del secreto => valor. Los vacíos no se crean (y su variable de entorno tampoco se declara).
  kv_valores = merge(
    local.gemini_enabled ? { "gemini-api-key" = var.gemini_api_key } : {},
    local.notify_enabled ? { "notify-webhook-url" = var.notify_webhook_url } : {},
    local.area_notify_secret,
    local.github_enabled ? { "github-app-private-key" = var.github_app_private_key } : {},
    { "alerts-ingest-token" = random_password.alerts_ingest.result },
    { for k, v in var.mcp_tokens : "mcp-token-${k}" => v },
  )
  mcp_env        = length(var.mcp_servers) > 0 ? { MCP_SERVIDORES = jsonencode(var.mcp_servers) } : {}
  mcp_secret_env = { for k in nonsensitive(keys(var.mcp_tokens)) : "MCP_TOKEN_${upper(k)}" => "mcp-token-${k}" }
  # Referencia por secreto (sin versión) para key_vault_secrets de cada app o job.
  kv_ref = { for k, s in azurerm_key_vault_secret.app : k => s.versionless_id }
}

module "secrets_kv" {
  source = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure/key-vault?ref=v0.4.0"

  name                       = local.kv_name
  resource_group_name        = module.rg.name
  location                   = module.rg.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  soft_delete_retention_days = 7
  tags                       = local.tags

  role_assignments = {
    apps = { principal_id = module.api_identity.principal_id, role_definition_name = "Key Vault Secrets User" }
    # Quien aplica Terraform escribe los valores.
    terraform = {
      principal_id         = data.azurerm_client_config.current.object_id
      role_definition_name = "Key Vault Secrets Officer"
      principal_type       = var.terraform_principal_type
    }
  }
}

resource "azurerm_key_vault_secret" "app" {
  for_each = nonsensitive(toset(keys(local.kv_valores)))

  name         = each.key
  value        = local.kv_valores[each.key]
  key_vault_id = module.secrets_kv.id
  # Recién creado el permiso, Azure tarda en propagarlo: si el primer apply responde 403, se vuelve a aplicar.
  depends_on = [module.secrets_kv]
}
