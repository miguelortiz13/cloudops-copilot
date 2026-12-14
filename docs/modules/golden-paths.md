# Golden paths

*Activos → Pedir infraestructura* (fase 8.3, [plan 13](../plan/13-areas-y-self-service.md)). Un desarrollador elige qué necesita y la plataforma propone el Terraform como **PR en el repositorio de su proyecto**. La plataforma no fusiona ni aplica: lo hace el proyecto con su pipeline.

| Camino | Qué crea | Costo |
|---|---|---|
| Base de datos SQL | Azure SQL serverless con la oferta gratuita, identidad administrada y sin contraseñas | 0 USD (se pausa al agotar el cupo) |
| Almacenamiento de archivos | Storage con un contenedor privado, solo Entra ID, TLS 1.2 | ≈ 0,02 USD por GB al mes |
| Bóveda de secretos | Key Vault con RBAC y protección de purga; una identidad administrada con *Key Vault Secrets User* | Centavos (por operación) |
| Servicio (Container App) | Container App en el entorno del proyecto, imagen de ejemplo, escala a cero, con su identidad | 0 USD en reposo |
| Cola de mensajes | Storage con una cola, solo Entra ID; la identidad conectada recibe *Storage Queue Data Contributor* | Centavos (por operación) |

El **servicio** solo se ofrece en proyectos con `container_app_environment` (referencia HCL a su entorno, p. ej. `module.cae.id`). El **ambiente efímero** es un stack con vencimiento (abajo).

## Stacks: un servicio completo (fase 9.2 a 9.6)

*Servicio completo* pide en una sola solicitud todo lo que un servicio necesita, con los módulos `stack-web-api`, `stack-worker` y `stack-web-completa` de `terraform-modules-iac` ([`stacks.py`](../../backend/app/dominios/activos/stacks.py)).

- **Manifiesto** (el contrato): `tier` (S, M o L según el entorno), `apps` (1 a 5 Container Apps), `sql`, `storage` (`containers`, `queues`), `jobs` (nombre y cron) y, en dev o lab con tier S, `expires_on` (hasta 14 días). Se rechaza cualquier campo desconocido. El PR crea `infra/terraform/stack_<nombre>.tf` con una sola llamada al módulo.
- **Vista previa** (`POST /api/activos/golden-paths/vista-stack`): recursos, costo estimado por tier, guardrails, quién aprueba y el Terraform; en un cambio, además el *diff* del manifiesto y el delta de costo.
- **Aprobación:** dev, tier S y dentro del tope se aprueba sola; lo demás lo revisa un administrador. El tier L exige un motivo largo. Con `budget_usd` en el proyecto, lo estimado de sus stacks vivos no puede superarlo.
- **Cambio** (`kind: cambio`, sobre un stack fusionado o activo): reemplaza el archivo; editarlo a mano deja el check en rojo (*pide un cambio en el panel*). Al fusionarse, el manifiesto del stack se actualiza.
- **Baja** (`kind: baja`): la revisa un administrador; el PR borra el archivo y el pipeline del proyecto destruye. Al fusionarse, el stack queda *retirado* y sale del catálogo de servicios.
- **Verificación** (paso `stacks` del recolector): los recursos llevan la tag `StackRequest` con el número de la solicitud. Con recursos, el stack pasa a *activo* y se registra en el catálogo de servicios (producto = proyecto); sin ellos a las 48 h del merge, *incompleto* (con aviso). A los 30 días de activo se guarda el costo real para compararlo con el estimado.
- **Ambiente efímero:** al vencer, la política pide y aprueba su baja y abre el PR.

**Adopción (9.4):** un complemento puede conectarse a `stack:<nombre>` (usa su identidad y va a su grupo de recursos). En la configuración del proyecto, `resource_group` (p. ej. `module.rg_existente.name`) e `identities` (referencias `module.x.principal_id`) permiten pedir sobre lo que el proyecto ya tenía.

**Especiales como excepción (9.6):** al aprobar una especial, el administrador fija hasta cuándo vale (90 días por defecto). El equipo escribe su Terraform y **vincula el PR** (número y archivo); el check `cloudops/guardrails` lo marca *fuera de catálogo* mientras la excepción esté vigente y en rojo al vencer.

## Flujo de aprobación (fase 9.1)

Cada pedido es una **solicitud** que revisa el administrador antes de que salga nada ([`solicitudes.py`](../../backend/app/dominios/activos/solicitudes.py), [plan 14](../plan/14-solicitudes-de-infraestructura.md)):

- **Del catálogo** (complemento) o **fuera del catálogo** (especial: texto libre con su costo mensual; al aprobarse queda registrada como excepción, sin PR).
- Estados: *en revisión* → *aprobada* (→ PR abierto → fusionado o cerrado), *cambios pedidos* (quien pidió corrige y la **reenvía**), *rechazada*, *cancelada*; *falló el PR* se **reintenta**.
- **Decide solo un administrador**, nunca sobre lo suyo; rechazar y pedir cambios exigen comentario. Se aprueba **por política** lo que pide un administrador y los complementos del entorno `dev` dentro del tope de costo (tier S).
- **Línea de tiempo** por solicitud: cada transición y cada comentario con quién y cuándo; todo va también a la auditoría (`solicitud.*`).
- **Avisos**: en el canal (dominio plataforma, que llega también al canal del área de plataforma) al pedir, reenviar, comentar, pedir cambios, rechazar y abrir el PR; en *Mis pendientes*, lo que espera tu revisión (más urgente después de 2 días) o falló, y al equipo lo que le pidieron corregir.

## Asistente de solicitud

*Activos → Pedir infraestructura → Del catálogo* guía en cuatro pasos y valida cada uno antes de avanzar:

1. **Qué necesitas**: tarjetas con lo que incluye cada recurso, el costo desde y cuántos niveles tiene. Solo aparecen los que el proyecto admite (el servicio necesita su entorno de Container Apps).
2. **Dónde y cómo**: proyecto (con su entorno), nombre, tamaño (almacenamiento), nivel y, opcionalmente, el servicio del proyecto que lo va a usar.
3. **Para qué**: el motivo que lee quien aprueba.
4. **Revisión**: costo mensual, si se aprueba sola o la revisa plataforma, qué recursos se crean, cómo usarlos desde el código (Python, Node, .NET, con identidad administrada) y la tabla de controles. El Terraform queda plegado para quien quiera verlo.

Tras aprobarse, el detalle de la solicitud conserva *Qué se crea y cómo usarlo*: las salidas de Terraform que dan los valores y los ejemplos de conexión.

### Niveles

| Recurso | S | M | L |
|---|---|---|---|
| Base de datos SQL | Gratis: 1 vCore, se pausa al agotar el cupo · USD 0 | Hasta 2 vCores, cobra el exceso · ≈ USD 20 | Hasta 4 vCores · ≈ USD 80 |
| Almacenamiento | LRS, papelera 7 días · USD 0,02/GB | ZRS, papelera 14 días, versionado · USD 0,025/GB | GZRS, papelera 30 días, versionado · USD 0,045/GB |
| Servicio | 0,25 vCPU, escala a cero · USD 0 | 0,5 vCPU, 1 a 3 réplicas · ≈ USD 40 | 1 vCPU, 2 a 5 réplicas · ≈ USD 155 |
| Bóveda de secretos | Un solo nivel · centavos | — | — |

Son opciones de los módulos de `terraform-modules-iac` v0.4.0 con precios de lista aproximados (tabla fija en `golden_paths.NIVELES`).

### Validaciones

| Regla | Dónde se ve | Qué pasa si no se cumple |
|---|---|---|
| Nombre de 3 a 10 minúsculas o números, empieza por letra | En vivo, paso 2 | No deja avanzar; el API responde 400 |
| Nombre libre: no hay otra solicitud en curso con ese nombre y recurso | Revisión | Control "Nombre y cupo" en rojo; no se envía |
| Cupo: hasta 3 solicitudes en curso por proyecto | Revisión | Igual que el anterior |
| Nivel permitido por entorno: `dev` y `lab` S o M; `qa` y `prod` S, M o L | En vivo (tarjeta deshabilitada) y revisión | Control "Nivel permitido" en rojo; 400 al enviar |
| Nivel L justificado: motivo de al menos 40 caracteres | En vivo, paso 3 | No deja avanzar; 400 al enviar |
| Motivo de al menos 5 caracteres | En vivo, paso 3 | No deja avanzar |
| Conexión: el servicio existe en el proyecto (solicitud con PR abierto o fusionado) | Revisión | Control "Conexión" en rojo; 400 al enviar |
| Costo por solicitud hasta USD 200 al mes | Revisión | Control "Costo" en rojo; más que eso va por *Fuera del catálogo* |
| Tags obligatorias, región del proyecto, módulos en versión fija, sin claves ni acceso anónimo, largo del nombre de la Container App | Revisión | Control en rojo |
| Aprobación automática solo en `dev`, nivel S y hasta USD 5, o si lo pide un administrador | Revisión ("se aprueba sola" o "la revisa plataforma") | Va a revisión del administrador |

Al conectar un recurso a un servicio, el PR incluye la asignación del rol de datos para la identidad del servicio (Storage Blob Data Contributor, Storage Queue Data Contributor o Key Vault Secrets User; en la base, la identidad del servicio queda como administrador de Entra). El check del PR acepta solo esas asignaciones (`Storage Blob Data Contributor`, `Storage Blob Data Reader`, `Storage Queue Data Contributor`, `Key Vault Secrets User`) y ningún otro `resource`.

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

**En pausa (14-dic-2026)**: los repositorios de la empresa están en GitHub; lo que sigue queda construido pero no se prueba ni se amplía por ahora. Un proyecto cuyo `repo` en `golden_paths` es `org/proyecto/repositorio` recibe sus PR en **Azure Repos** ([`azure_devops.py`](../../backend/app/services/azure_devops.py)), con el mismo flujo, la misma revisión y el mismo check. No hace falta un PAT: se usa la **identidad administrada del API**.

1. En la organización de Azure DevOps: *Organization settings → Users → Add users*, la identidad del API (`terraform output identity_principal_id`), nivel de acceso **Basic**.
2. En el repositorio: *Contribute*, *Create branch* y *Contribute to pull requests* para esa identidad (o un grupo que la contenga).
3. Política de la rama base: exigir PR y, si se quiere bloquear lo que no cumple, un *status check* `cloudops/guardrails`.
4. Con `private = true` se verifica que el **proyecto** de Azure DevOps sea privado antes de escribir.

Diferencias con GitHub: el check va como estado del commit (*Git commit statuses*), el PR se reconoce como `pullrequest/<n>` y, al fusionarse o abandonarse, la solicitud pasa a *fusionado* o *cerrado* igual que en GitHub.

La rama principal de cada repositorio debe exigir PR: el permiso de contenido permitiría escribir en una rama sin proteger.
