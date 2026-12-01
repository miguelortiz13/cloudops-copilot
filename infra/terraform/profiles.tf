# ---------------------------------------------------------------------------
# Perfiles por área y equipos de desarrollo (fase 8.1, docs/plan/13)
# ---------------------------------------------------------------------------
#
# Un grupo de seguridad por área y uno por equipo. Estar en un grupo de estos
# NO da acceso: para entrar hace falta estar asignado a las apps (identity.tf),
# y los miembros se asignarán cuando el backend aplique el perfil y el alcance.
# Asignarlos antes les daría el rol Lector, que hoy ve todo.

locals {
  areas = {
    soporte      = "Soporte / NOC: gestiona incidentes, silencios y SLOs."
    seguridad    = "Seguridad: gestiona hallazgos, exposición y excepciones."
    cumplimiento = "Calidad y cumplimiento: aprueba excepciones; ve auditoría y reportes."
    finops       = "FinOps: gestiona costos y ahorro."
    plataforma   = "Platform engineers: gestionan activos y operación y administran la plataforma."
    direccion    = "Dirección: ve resumen, costos, riesgo, operación y reportes."
  }
}

resource "azuread_group" "area" {
  for_each         = local.areas
  display_name     = "${var.app_display_name} ${var.environment} - Área ${each.key}"
  description      = "${each.value} Perfil de ${var.app_display_name} (${var.environment}); administrado con Terraform."
  security_enabled = true
  owners           = [data.azuread_client_config.current.object_id]
  # La membresia la define Terraform (area_members), no el portal.
  members = lookup(var.area_members, each.key, [])
}

resource "azuread_group" "team" {
  for_each         = var.teams
  display_name     = "${var.app_display_name} ${var.environment} - Equipo ${each.key}"
  description      = "Equipo de desarrollo: solo ve lo suyo. Perfil de ${var.app_display_name} (${var.environment}); administrado con Terraform."
  security_enabled = true
  owners           = [data.azuread_client_config.current.object_id]
  members          = each.value.members
}
