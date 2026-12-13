# Golden paths

*Activos → Pedir infraestructura* (fase 8.3, [plan 13](../plan/13-areas-y-self-service.md)). Un desarrollador elige qué necesita y la plataforma propone el Terraform como **PR en el repositorio de su proyecto**. La plataforma no fusiona ni aplica: lo hace el proyecto con su pipeline.

| Camino | Qué crea | Costo |
|---|---|---|
| Base de datos SQL | Azure SQL serverless con la oferta gratuita, identidad administrada y sin contraseñas | 0 USD (se pausa al agotar el cupo) |
| Almacenamiento de archivos | Storage con un contenedor privado, solo Entra ID, TLS 1.2 | ≈ 0,02 USD por GB al mes |
| Bóveda de secretos | Key Vault con RBAC y protección de purga; una identidad administrada con *Key Vault Secrets User* | Centavos (por operación) |
| Servicio (Container App) | Container App en el entorno del proyecto, imagen de ejemplo, escala a cero, con su identidad | 0 USD en reposo |

El **servicio** solo se ofrece en proyectos con `container_app_environment` (referencia HCL a su entorno, p. ej. `module.cae.id`). **Cola** y **ambiente efímero** no están: `terraform-modules-iac` no tiene módulo de colas (Service Bus o colas de Storage) y el ambiente por rama necesita su propio ciclo de vida; se proponen en ese repositorio.

## Flujo de aprobación (fase 9.1)

Cada pedido es una **solicitud** que revisa el administrador antes de que salga nada ([`solicitudes.py`](../../backend/app/dominios/activos/solicitudes.py), [plan 14](../plan/14-solicitudes-de-infraestructura.md)):

- **Del catálogo** (complemento) o **fuera del catálogo** (especial: texto libre con su costo mensual; al aprobarse queda registrada como excepción, sin PR).
- Estados: *en revisión* → *aprobada* (→ PR abierto → fusionado o cerrado), *cambios pedidos* (quien pidió corrige y la **reenvía**), *rechazada*, *cancelada*; *falló el PR* se **reintenta**.
- **Decide solo un administrador**, nunca sobre lo suyo; rechazar y pedir cambios exigen comentario. Se aprueba **por política** lo que pide un administrador y los complementos del entorno `dev` dentro del tope de costo (tier S).
- **Línea de tiempo** por solicitud: cada transición y cada comentario con quién y cuándo; todo va también a la auditoría (`solicitud.*`).
- **Avisos**: en el canal (dominio plataforma, que llega también al canal del área de plataforma) al pedir, reenviar, comentar, pedir cambios, rechazar y abrir el PR; en *Mis pendientes*, lo que espera tu revisión (más urgente después de 2 días) o falló, y al equipo lo que le pidieron corregir.

## Cómo funciona

1. El código sale de plantillas ([`golden_paths.py`](../../backend/app/dominios/activos/golden_paths.py)) con los módulos de `terraform-modules-iac` en una versión fija. Quien pide solo escribe un nombre corto validado; la IA no interviene.
2. *Revisar* muestra el Terraform y los guardrails (tags obligatorias, región y entorno, versión de módulos, seguridad, costo). Si uno no cumple, no se puede pedir.
3. *Abrir el PR* agrega **un archivo** `infra/terraform/gp_<tipo>_<nombre>.tf`. El plan lo calcula el pipeline del proyecto.
4. La solicitud sigue el estado del PR y queda en la auditoría (`golden_path.pedir`).
5. **Guardrails en el PR:** el commit lleva el check `cloudops/guardrails`. Si alguien edita el archivo, la plataforma revisa lo que quedó en la cabeza del PR: solo bloques `module` y `output`, módulos de `terraform-modules-iac` en una versión fija, `tags` del módulo naming en cada módulo, región del proyecto y nada de claves compartidas, tráfico inseguro ni bóveda sin protección de purga. Sin webhook, un commit nuevo se revisa al abrir *Pedir infraestructura* (cada 2 minutos como mucho); hacer obligatorio el check en la rama base bloquea la fusión hasta que se revise.

**Quién pide:** el equipo dueño del proyecto o quien gestiona activos. Máximo 3 solicitudes en curso por proyecto. **Requisito del repositorio:** la estructura estándar (`module.rg`, `var.owner`, `data.azurerm_client_config.current`, y los proveedores `azurerm` y `azapi`).

**Privacidad:** en un repositorio público el PR no lleva el correo de quien pide ni el motivo; la tag `Owner` es el responsable del proyecto. Con `private = true` la tag lleva el correo, y si el repositorio resulta no serlo no se escribe nada.

## Conectar la GitHub App

Una GitHub App y no un token personal: permisos mínimos, solo los repositorios elegidos y tokens de una hora limitados a uno de ellos ([`github_app.py`](../../backend/app/services/github_app.py)).

1. GitHub → *Settings → Developer settings → GitHub Apps → New*: webhook desactivado; permisos de repositorio **Contents: Read and write**, **Pull requests: Read and write** y **Commit statuses: Read and write** (para el check; sin él, el PR se abre igual), ninguno más.
2. Generar una clave privada e instalar la App **solo en los repositorios de los proyectos**.
3. Terraform: `github_app_id`, `golden_paths` y `TF_VAR_github_app_private_key` (la clave, nunca en un archivo del repositorio).

## Conectar Azure DevOps (plan 15 · A6)

Un proyecto cuyo `repo` en `golden_paths` es `org/proyecto/repositorio` recibe sus PR en **Azure Repos** ([`azure_devops.py`](../../backend/app/services/azure_devops.py)), con el mismo flujo, la misma revisión y el mismo check. No hace falta un PAT: se usa la **identidad administrada del API**.

1. En la organización de Azure DevOps: *Organization settings → Users → Add users*, la identidad del API (`terraform output identity_principal_id`), nivel de acceso **Basic**.
2. En el repositorio: *Contribute*, *Create branch* y *Contribute to pull requests* para esa identidad (o un grupo que la contenga).
3. Política de la rama base: exigir PR y, si se quiere bloquear lo que no cumple, un *status check* `cloudops/guardrails`.
4. Con `private = true` se verifica que el **proyecto** de Azure DevOps sea privado antes de escribir.

Diferencias con GitHub: el check va como estado del commit (*Git commit statuses*), el PR se reconoce como `pullrequest/<n>` y, al fusionarse o abandonarse, la solicitud pasa a *fusionado* o *cerrado* igual que en GitHub.

La rama principal de cada repositorio debe exigir PR: el permiso de contenido permitiría escribir en una rama sin proteger.
