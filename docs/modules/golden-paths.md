# Golden paths

*Activos → Pedir infraestructura* (fase 8.3, [plan 13](../plan/13-areas-y-self-service.md)). Un desarrollador elige qué necesita y la plataforma propone el Terraform como **PR en el repositorio de su proyecto**. La plataforma no fusiona ni aplica: lo hace el proyecto con su pipeline.

| Camino | Qué crea | Costo |
|---|---|---|
| Base de datos SQL | Azure SQL serverless con la oferta gratuita, identidad administrada y sin contraseñas | 0 USD (se pausa al agotar el cupo) |
| Almacenamiento de archivos | Storage con un contenedor privado, solo Entra ID, TLS 1.2 | ≈ 0,02 USD por GB al mes |

## Cómo funciona

1. El código sale de plantillas ([`golden_paths.py`](../../backend/app/dominios/activos/golden_paths.py)) con los módulos de `terraform-modules-iac` en una versión fija. Quien pide solo escribe un nombre corto validado; la IA no interviene.
2. *Revisar* muestra el Terraform y los guardrails (tags obligatorias, región y entorno, versión de módulos, seguridad, costo). Si uno no cumple, no se puede pedir.
3. *Abrir el PR* agrega **un archivo** `infra/terraform/gp_<tipo>_<nombre>.tf`. El plan lo calcula el pipeline del proyecto.
4. La solicitud sigue el estado del PR y queda en la auditoría (`golden_path.pedir`).

**Quién pide:** el equipo dueño del proyecto o quien gestiona activos. Máximo 3 solicitudes en curso por proyecto. **Requisito del repositorio:** la estructura estándar (`module.rg`, `var.owner`, `data.azurerm_client_config.current`, y los proveedores `azurerm` y `azapi`).

**Privacidad:** en un repositorio público el PR no lleva el correo de quien pide ni el motivo; la tag `Owner` es el responsable del proyecto. Con `private = true` la tag lleva el correo, y si el repositorio resulta no serlo no se escribe nada.

## Conectar la GitHub App

Una GitHub App y no un token personal: permisos mínimos, solo los repositorios elegidos y tokens de una hora limitados a uno de ellos ([`github_app.py`](../../backend/app/services/github_app.py)).

1. GitHub → *Settings → Developer settings → GitHub Apps → New*: webhook desactivado; permisos de repositorio **Contents: Read and write** y **Pull requests: Read and write**, ninguno más.
2. Generar una clave privada e instalar la App **solo en los repositorios de los proyectos**.
3. Terraform: `github_app_id`, `golden_paths` y `TF_VAR_github_app_private_key` (la clave, nunca en un archivo del repositorio).

La rama principal de cada repositorio debe exigir PR: el permiso de contenido permitiría escribir en una rama sin proteger.
