# ---------------------------------------------------------------------------
# Bóveda de evidencia de continuidad (plan 16, 10.3)
# ---------------------------------------------------------------------------
# Dos contenedores con política de inmutabilidad por tiempo: lo que se sube no se puede borrar ni cambiar hasta que
# pasen 2 años (10 para los servicios del sector salud). El API escribe con su identidad, solo en estos contenedores, y
# nunca sobrescribe. Mientras la política no esté bloqueada se puede quitar (y así destruir un entorno de prueba);
# bloqueada (`evidence_lock = true`) ya nadie la acorta ni la quita, ni siquiera un administrador de la suscripción.

locals {
  evidencia = { "evidencia-2a" = 730, "evidencia-10a" = 3650 }
}

resource "azurerm_storage_container_immutability_policy" "evidencia" {
  for_each = local.evidencia

  storage_container_resource_manager_id = module.storage.container_ids[each.key]
  immutability_period_in_days           = each.value
  protected_append_writes_enabled       = false
  locked                                = var.evidence_lock
}

resource "azurerm_role_assignment" "evidencia" {
  for_each = local.evidencia

  scope                = module.storage.container_ids[each.key]
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = module.api_identity.principal_id
}
