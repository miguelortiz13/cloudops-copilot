# ---------------------------------------------------------------------------
# Destino del despliegue
# ---------------------------------------------------------------------------
variable "subscription_id" {
  description = "Suscripcion de Azure donde se despliega la plataforma."
  type        = string
}

variable "location" {
  description = "Region de Azure para los recursos."
  type        = string
  default     = "eastus2"
}

variable "static_web_app_location" {
  description = "Region de la Static Web App (no todas las regiones la ofrecen)."
  type        = string
  default     = "eastus2"
}

variable "name_prefix" {
  description = "Prefijo de los nombres de recursos (minusculas, digitos y guiones)."
  type        = string
  default     = "cloudops"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,16}$", var.name_prefix))
    error_message = "name_prefix debe tener 3-16 caracteres en minusculas, digitos o guiones."
  }
}

variable "environment" {
  description = "Ambiente (dev, qa, prod)."
  type        = string
  default     = "dev"
}

variable "tags" {
  description = "Tags adicionales de los recursos de la plataforma."
  type        = map(string)
  default     = {}
}

# ---------------------------------------------------------------------------
# Imagen del API (pública en GitHub Container Registry)
# ---------------------------------------------------------------------------
variable "api_image" {
  description = "Imagen del API al crear la Container App. Después la actualiza el despliegue continuo."
  type        = string
  default     = "ghcr.io/miguelortiz13/cloudops-copilot-api:latest"
}

# ---------------------------------------------------------------------------
# Que observa la plataforma
# ---------------------------------------------------------------------------
variable "observed_subscription_ids" {
  description = "Suscripciones sobre las que la identidad de la plataforma recibe Reader."
  type        = list(string)
}

variable "observed_management_group_ids" {
  description = "Grupos de administración sobre los que la identidad recibe Reader: cubre sus suscripciones actuales y las que se creen dentro, sin agregarlas una por una. Las suscripciones fuera de esos grupos van en observed_subscription_ids."
  type        = list(string)
  default     = []
}

variable "tfstate_sources" {
  description = "Cuentas con estados de Terraform a escanear (lectura de blobs)."
  type = list(object({
    storage_account_id = string
    container          = string
  }))
  default = []
}

# ---------------------------------------------------------------------------
# Organizacion
# ---------------------------------------------------------------------------
variable "app_display_name" {
  description = "Nombre visible de la plataforma."
  type        = string
  default     = "CloudOps Copilot"
}

variable "org_name" {
  description = "Nombre con el que se presentan los agentes."
  type        = string
  default     = "tu organización"
}

variable "mandatory_tags" {
  description = "Tags obligatorias que la plataforma evalua."
  type        = list(string)
  default     = ["Environment", "Project", "ManagedBy"]
}

variable "showback_tags" {
  description = "Dimensiones de atribucion de gasto."
  type        = list(string)
  default     = ["Project", "Environment"]
}

# ---------------------------------------------------------------------------
# Acceso
# ---------------------------------------------------------------------------
variable "role_members" {
  description = <<-EOT
    Miembros de cada grupo de seguridad de la plataforma: Admin | Operator | Reader
    => lista de object ids de Entra ID. El grupo define el rol (docs/security.md).
    Vacío = quien ejecuta Terraform, en Admin.
  EOT
  type        = map(list(string))
  default     = {}

  validation {
    condition     = alltrue([for r in keys(var.role_members) : contains(["Reader", "Operator", "Admin"], r)])
    error_message = "Las claves deben ser Reader, Operator o Admin."
  }
}

variable "private_network" {
  description = "Despliegue corporativo (plan 15, A7): VNet, entorno de Container Apps interno, endpoints privados y Front Door Premium con WAF como unica entrada. Requiere web_image."
  type        = bool
  default     = false
}

variable "vnet_address_space" {
  description = "Rango de la VNet (/16): /23 para Container Apps y /24 para endpoints privados. Debe no chocar con las redes de la empresa."
  type        = string
  default     = "10.60.0.0/16"
}

variable "web_image" {
  description = "Imagen del panel (frontend/Dockerfile, construida con VITE_API_URL=/) para private_network. Vacio sin red privada."
  type        = string
  default     = ""
}

variable "waf_mode" {
  description = "Modo del WAF de Front Door: Detection para observar la primera semana, Prevention para bloquear."
  type        = string
  default     = "Prevention"

  validation {
    condition     = contains(["Detection", "Prevention"], var.waf_mode)
    error_message = "Detection o Prevention."
  }
}

variable "openai" {
  description = "Azure OpenAI (plan 15, A7): cuenta, despliegue de chat y de embeddings; el API pasa a LLM_PROVIDER=azure-openai con su identidad. null = sin Azure OpenAI."
  type = object({
    location           = string
    chat_model         = optional(string, "gpt-4.1-mini")
    chat_version       = optional(string, "2025-04-14")
    chat_capacity      = optional(number, 50)
    embeddings_model   = optional(string, "text-embedding-3-small")
    embeddings_version = optional(string, "1")
  })
  default = null
}

variable "api_min_replicas" {
  description = "Replicas minimas del API. 0 = escala a cero sin trafico (laboratorio); en produccion, 2 o mas (plan 15, A1)."
  type        = number
  default     = 0
}

variable "api_max_replicas" {
  description = "Replicas maximas del API. Con mas de una, cupos, tokens MCP y registros ya son compartidos (plan 15, A1)."
  type        = number
  default     = 1

  validation {
    condition     = var.api_max_replicas >= 1 && var.api_max_replicas >= var.api_min_replicas
    error_message = "api_max_replicas debe ser al menos 1 y no menor que api_min_replicas."
  }
}

variable "access_review_enabled" {
  description = <<-EOT
    Revisión trimestral de accesos (fase 8.4): da a la identidad del API el permiso de Microsoft Graph
    GroupMember.Read.All para leer quién está en cada grupo de rol, área y equipo. Sin él, la revisión
    muestra solo los accesos temporales y los tokens MCP.
  EOT
  type        = bool
  default     = false
}

variable "profiles_enabled" {
  description = <<-EOT
    Filtra el API por área y equipo y asigna a las apps a los miembros de area_members y teams.
    Desde entonces, quien no esté en un grupo de rol, área o equipo no ve datos.
  EOT
  type        = bool
  default     = false
}

variable "area_members" {
  description = "Miembros de cada grupo de área (profiles.tf): área => object ids de Entra ID."
  type        = map(list(string))
  default     = {}

  validation {
    condition     = alltrue([for a in keys(var.area_members) : contains(["soporte", "seguridad", "cumplimiento", "finops", "plataforma", "direccion"], a)])
    error_message = "Las áreas son: soporte, seguridad, cumplimiento, finops, plataforma y direccion."
  }
}

variable "teams" {
  description = <<-EOT
    Equipos de desarrollo: nombre => miembros (object ids de Entra ID) y su alcance:
    valores de la tag Project, cuentas (uid) y namespaces ("cluster/namespace").
  EOT
  type = map(object({
    members    = optional(list(string), [])
    projects   = optional(list(string), [])
    accounts   = optional(list(string), [])
    namespaces = optional(list(string), [])
  }))
  default = {}

  validation {
    condition     = alltrue([for n, t in var.teams : can(regex("^[a-z0-9-]{2,40}$", n)) && length(t.projects) + length(t.accounts) + length(t.namespaces) > 0])
    error_message = "Cada equipo lleva un nombre en minúsculas y al menos un proyecto, cuenta o namespace."
  }
}

variable "allow_azure_cli" {
  description = "Preautoriza Azure CLI para pedir tokens del API (pruebas y scripts)."
  type        = bool
  default     = true
}

variable "local_redirect_uris" {
  description = "Redirect URIs adicionales para desarrollo local."
  type        = list(string)
  default     = ["http://localhost:5173/"]
}

# ---------------------------------------------------------------------------
# Motor cognitivo (opcional)
# ---------------------------------------------------------------------------
variable "monthly_budgets_usd" {
  description = "Presupuesto mensual en USD por nube para los avisos del job, p. ej. { azure = 5, aws = 5 }. Vacio = sin avisos de presupuesto."
  type        = map(number)
  default     = {}
}

variable "notify_webhook_url" {
  description = "Webhook de Discord, Slack o Teams (Workflows) para los avisos del job. Vacio = sin avisos."
  type        = string
  default     = ""
  sensitive   = true
}

variable "notify_area_webhooks" {
  description = "Canal propio por área (fase 8.5): { finops = \"https://hooks.slack.com/...\", soporte = \"https://discord.com/api/webhooks/...\" }. Cada área recibe, además del canal general, los avisos de los dominios que ve. Áreas: soporte, seguridad, cumplimiento, finops, plataforma, direccion."
  type        = map(string)
  default     = {}
  sensitive   = true

  validation {
    condition     = alltrue([for a, u in var.notify_area_webhooks : contains(["soporte", "seguridad", "cumplimiento", "finops", "plataforma", "direccion"], a) && startswith(u, "https://")])
    error_message = "Cada clave debe ser un área (soporte, seguridad, cumplimiento, finops, plataforma, direccion) y cada URL, https."
  }
}

variable "gemini_api_key" {
  description = "API key de Google Gemini. Vacia = motor de reglas local."
  type        = string
  default     = ""
  sensitive   = true
}

variable "github_app_id" {
  description = "ID de la GitHub App de los golden paths (fase 8.3)."
  type        = string
  default     = ""
}

variable "github_app_private_key" {
  description = "Clave privada (PEM) de la GitHub App. Vacía = los golden paths solo muestran el Terraform."
  type        = string
  default     = ""
  sensitive   = true
}

variable "golden_paths" {
  description = <<-EOT
    Proyectos que pueden pedir infraestructura: proyecto => repositorio donde se abre el PR (GitHub dueño/repo o Azure DevOps
    org/proyecto/repo, con la identidad del API como usuario de la organización), su rama base, entorno y
    regiones. private = true solo si el repositorio lo es: entonces la tag Owner lleva el correo de quien pide.
    container_app_environment: referencia HCL al entorno de Container Apps del proyecto (p. ej. module.cae.id); sin ella
    no se ofrece el camino "servicio". resource_group (p. ej. module.rg_existente.name) e identities
    (module.x.principal_id) permiten pedir sobre lo que el proyecto ya tenía; budget_usd topa lo estimado de sus stacks.
  EOT
  type = map(object({
    repo          = string
    base          = optional(string, "main")
    environment   = optional(string, "prod")
    location      = string
    sql_location  = optional(string)
    branch_prefix = optional(string, "feature/")
    private       = optional(bool, false)

    container_app_environment = optional(string)
    # Adopción (plan 14, 9.4): grupo de recursos e identidades que el proyecto ya tiene, y su presupuesto mensual en USD.
    resource_group = optional(string)
    identities     = optional(list(string))
    budget_usd     = optional(number)
  }))
  default = {}

  validation {
    condition     = alltrue([for n, p in var.golden_paths : can(regex("^[a-z][a-z0-9]{1,14}$", n)) && can(regex("^[A-Za-z0-9-]+/([A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+$", p.repo))])
    error_message = "Cada proyecto lleva un nombre en minúsculas sin guiones y repo como dueño/repositorio (GitHub) u org/proyecto/repositorio (Azure DevOps)."
  }
}

variable "gemini_model" {
  description = "Modelo de Gemini."
  type        = string
  default     = "gemini-3.5-flash"
}

# ---------------------------------------------------------------------------
# Despliegue continuo
# ---------------------------------------------------------------------------
variable "github_repository" {
  description = <<-EOT
    Repositorio de GitHub autorizado a desplegar, tal como aparece en el claim
    `sub` del token OIDC. Los repositorios nuevos usan el formato inmutable
    `propietario@id/nombre@id`: consultarlo con
    `gh api repos/<propietario>/<nombre> --jq '"\(.owner.login)@\(.owner.id)/\(.name)@\(.id)"'`.
  EOT
  type        = string
  default     = "miguelortiz13@89714460/cloudops-copilot@1406664105"
}

# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
variable "sql_location" {
  description = "Región de Azure SQL. Puede diferir de `location`: en suscripciones de pago por uso Azure restringe la creación de servidores SQL en algunas regiones (eastus2 y eastus en este caso; error ProvisioningDisabled)."
  type        = string
  default     = "centralus"
}


variable "cost_export_url" {
  description = "Exportacion FOCUS de Cost Management (plan 15, A3): https://<cuenta>.blob.core.windows.net/<contenedor>/<prefijo>. Vacio = consulta por suscripcion."
  type        = string
  default     = ""

  validation {
    condition     = var.cost_export_url == "" || can(regex("^https://[a-z0-9]+\\.blob\\.core\\.windows\\.net/[a-z0-9-]+", var.cost_export_url))
    error_message = "cost_export_url debe ser https://<cuenta>.blob.core.windows.net/<contenedor>[/<prefijo>]."
  }
}

variable "cost_export_storage_account_id" {
  description = "Id de la cuenta de storage de la exportacion de costos: se le da Storage Blob Data Reader a la identidad del API. Vacio = el rol se asigna aparte."
  type        = string
  default     = ""
}

variable "findings_external_sources" {
  description = "Fuentes de hallazgos ademas de las reglas propias (plan 15, A4): \"defender\" (Defender for Cloud) y/o \"policy\" (Azure Policy)."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for f in var.findings_external_sources : contains(["defender", "policy"], f)])
    error_message = "Solo \"defender\" y \"policy\"."
  }
}

variable "inventory_cron" {
  description = "Inventario por hora, p. ej. \"30 * * * *\" (plan 15, A3). Vacio = solo el job diario. Evitar la hora del job diario."
  type        = string
  default     = ""
}

variable "collector_cron" {
  description = "Horario del recolector diario (cron, UTC). Por defecto 06:00 UTC: Cost Management ya consolidó el día anterior. Debe ser diario a una hora fija: el API calcula con esa hora cuándo vencen las vistas precalculadas."
  type        = string
  default     = "0 6 * * *"

  validation {
    condition     = can(regex("^[0-9]+ [0-9]+ \\* \\* \\*$", var.collector_cron))
    error_message = "collector_cron debe ser diario a una hora fija, por ejemplo \"0 6 * * *\"."
  }
}

# ---------------------------------------------------------------------------
# AWS (fase 2)
# ---------------------------------------------------------------------------
variable "aws_account_id" {
  description = "Cuenta de AWS que observa la plataforma (federación OIDC, aws.tf). Vacío = sin AWS."
  type        = string
  default     = ""

  validation {
    condition     = can(regex("^([0-9]{12})?$", var.aws_account_id))
    error_message = "aws_account_id debe tener 12 dígitos o estar vacío."
  }
}

variable "aws_region" {
  description = "Región de AWS para los recursos de la plataforma. us-east-1: ahí viven la facturación y los exports de costos."
  type        = string
  default     = "us-east-1"
}

# ---------------------------------------------------------------------------
# Kubernetes (agente en el clúster, docs/plan/08-kubernetes.md)
# ---------------------------------------------------------------------------
variable "kubernetes_clusters" {
  description = "Clústeres que reportan con el agente (AKS, EKS o fuera de la nube). Cada uno tiene su contenedor k8s-<nombre> y su URL de subida (output kubernetes_agent_upload_urls)."
  type        = set(string)
  default     = []

  validation {
    condition     = alltrue([for c in var.kubernetes_clusters : can(regex("^[a-z0-9]([a-z0-9-]{0,57}[a-z0-9])?$", c)) && !strcontains(c, "--")])
    error_message = "Nombres en minúsculas, dígitos y guiones (hasta 59 caracteres, sin guiones dobles)."
  }
}

variable "kubernetes_agent_sas_expiry" {
  description = "Vencimiento de las SAS de subida de los agentes (AAAA-MM-DD). Al cambiarlo, aplicar y actualizar el secret en cada clúster."
  type        = string
  default     = "2027-10-31"
}

variable "kubernetes_watch_cron" {
  description = "Cada cuánto el job k8s-watch revisa las fotos de los clústeres y avisa (cron, UTC). Cada ejecución dura segundos y no abre la base."
  type        = string
  default     = "*/10 * * * *"
}

variable "mcp_servers" {
  description = "Servidores MCP externos que el chat usa como cliente (plan 11, IA-3): nombre => url, dominio que lo ve y herramientas permitidas (solo lectura)."
  type = map(object({
    url          = string
    dominio      = optional(string, "operacion")
    herramientas = list(string)
  }))
  default = {}
}

variable "mcp_tokens" {
  description = "Token de cada servidor MCP externo (p. ej. un fine-grained PAT de GitHub de solo lectura). Va a Key Vault."
  type        = map(string)
  default     = {}
  sensitive   = true
}

variable "terraform_principal_type" {
  description = "Tipo de quien aplica Terraform (recibe Key Vault Secrets Officer en la bóveda de secretos): User en local, ServicePrincipal en un pipeline con OIDC."
  type        = string
  default     = "User"
  validation {
    condition     = contains(["User", "ServicePrincipal", "Group"], var.terraform_principal_type)
    error_message = "User, ServicePrincipal o Group."
  }
}

variable "evidence_lock" {
  description = "Bloquea la política de inmutabilidad de la bóveda de evidencia. Es irreversible: después nadie la acorta ni la quita, y la cuenta no se puede borrar mientras haya evidencia vigente. Activarlo en producción cuando la retención esté decidida."
  type        = bool
  default     = false
}
