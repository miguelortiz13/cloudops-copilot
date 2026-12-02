# ---------------------------------------------------------------------------
# Perfiles por área y equipos de desarrollo (fase 8.1, docs/plan/13)
# ---------------------------------------------------------------------------
#
# Un grupo de seguridad por área y uno por equipo. Estar en un grupo de estos
# NO da acceso: para entrar hace falta estar asignado a las apps. Con
# profiles_enabled el API filtra por perfil y, después, se asignan los miembros.
# Asignarlos antes les daría el rol Lector, que sin perfiles ve todo: por eso
# las asignaciones dependen del API ya actualizado.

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

locals {
  profiles_env = var.profiles_enabled ? {
    AUTHZ_AREAS = jsonencode({ for a, g in azuread_group.area : g.object_id => a })
    AUTHZ_TEAMS = jsonencode({ for n, g in azuread_group.team : g.object_id => {
      name       = n
      projects   = var.teams[n].projects
      accounts   = var.teams[n].accounts
      namespaces = var.teams[n].namespaces
    } })
  } : {}

  # Quien ya entra por su rol (identity.tf) no se asigna dos veces.
  profile_users = var.profiles_enabled ? setsubtract(
    toset(flatten(concat(values(var.area_members), [for t in values(var.teams) : t.members]))),
    toset(local.allowed_users),
  ) : toset([])
}

resource "azuread_app_role_assignment" "profile_api" {
  for_each            = local.profile_users
  app_role_id         = random_uuid.app_role["Reader"].result
  principal_object_id = each.key
  resource_object_id  = azuread_service_principal.api.object_id
  depends_on          = [module.api]
}

resource "azuread_app_role_assignment" "profile_spa" {
  for_each            = local.profile_users
  app_role_id         = "00000000-0000-0000-0000-000000000000"
  principal_object_id = each.key
  resource_object_id  = azuread_service_principal.spa.object_id
  depends_on          = [module.api]
}

# Revisión trimestral de accesos (fase 8.4): la identidad del API lee los miembros de los grupos.
# GroupMember.Read.All alcanza los grupos del tenant (solo lectura de membresía y datos básicos).
data "azuread_service_principal" "graph" {
  count     = var.access_review_enabled ? 1 : 0
  client_id = "00000003-0000-0000-c000-000000000000" # Microsoft Graph
}

resource "azuread_app_role_assignment" "api_graph_group_members" {
  count               = var.access_review_enabled ? 1 : 0
  app_role_id         = data.azuread_service_principal.graph[0].app_role_ids["GroupMember.Read.All"]
  principal_object_id = module.api_identity.principal_id
  resource_object_id  = data.azuread_service_principal.graph[0].object_id
}
