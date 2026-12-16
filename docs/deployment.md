# Despliegue en Azure

La plataforma se despliega con un diseño de **costo cercano a cero**: el API escala a cero réplicas cuando nadie lo usa, el panel es una Static Web App gratuita, no hay ningún secreto de Azure en la configuración porque la identidad es administrada, y las demás credenciales viven en Key Vault. Para un tenant corporativo hay una variante privada ([despliegue privado](#despliegue-privado-plan-15)).

## Recursos que se crean

`infra/terraform` crea todo en `rg-<prefijo>-<ambiente>` (por defecto `rg-cloudops-dev`):

| Recurso | Nombre | Notas | Costo |
|---|---|---|---|
| Container Apps Environment | `cae-cloudops-dev` | Consumo; logs a `log-cloudops-dev` | $0 |
| Container App (API) | `ca-cloudops-dev-api` | 0,5 vCPU / 1 GiB, **0 a 1 réplicas** (`api_min_replicas`, `api_max_replicas`) | $0 dentro del cupo gratuito mensual |
| Identidad administrada | `id-cloudops-dev` | Reader, Storage Blob Data Reader | $0 |
| Identidad de despliegue | `id-cloudops-dev-deploy` | Contributor solo sobre el grupo de recursos; credencial federada para GitHub Actions | $0 |
| Storage Account + File Share | `stcloudopsdevdata` / `cloudops-data` (1 GB) | Montado en `/data` (`DATA_DIR`) | centavos |
| Static Web App (panel) | `stapp-cloudops-dev` | SKU Free | $0 |
| Container Apps Job (recolector) | `caj-cloudops-dev-collector` | Diario a las 06:00 UTC (`collector_cron`), 0,5 vCPU / 1 GiB, misma imagen e identidad que el API | $0 dentro del cupo gratuito |
| Servidor Azure SQL | `sql-cloudops-dev-<sufijo>` | **centralus** (ver nota). Solo Entra ID; TLS 1.2 | $0 |
| Base de datos | `sqldb-cloudops-dev` | Serverless 0,5-1 vCore, 32 GB, **oferta gratuita** con pausa automática al agotar el cupo | $0 |
| App registrations (Entra ID) | `CloudOps Copilot API (dev)` y `CloudOps Copilot (dev)` | Acceso solo para usuarios asignados | $0 |
| Grupos de Entra ID | Uno por rol, y con `profiles_enabled` uno por área y por equipo | Miembros en `role_members`, `area_members` y `teams` | $0 |
| Key Vault | `kv-cloudops-dev-<sufijo>` | RBAC; webhooks, clave del modelo y de la GitHub App como secretos que las apps leen por referencia; borrado recuperable de 7 días y protección contra purga | centavos |
| Log Analytics | `log-cloudops-dev` | Logs de consola de API y jobs; tope de 0,1 GB al día y 30 días | $0 (dentro de los 5 GB gratis) |
| Container Apps Job (k8s-watch) | `caj-cloudops-dev-k8s-watch` | Con `kubernetes_clusters` y avisos configurados: cada 10 minutos, incidencias y chequeos de URLs | $0 dentro del cupo gratuito |
| Container Apps Job (inventario) | `caj-cloudops-dev-inventory` | Solo con `inventory_cron`: inventario por hora | $0 dentro del cupo gratuito |

**Base de datos.** La oferta gratuita incluye 100.000 vCore-segundos y 32 GB al mes. Al agotarse, la base se pausa hasta el mes siguiente en lugar de facturar el excedente (`freeLimitExhaustionBehavior = AutoPause`), así que el costo no puede pasar de USD 0; la plataforma sigue respondiendo en vivo. Se pausa sola tras 60 minutos sin conexiones (la oferta no admite otro valor) y la primera conexión posterior tarda hasta un minuto. Sin la oferta, el mismo uso costaría USD 0,52 por vCore-hora más USD 0,115 por GB-mes. Está en **centralus** porque Azure restringe la creación de servidores SQL en eastus2 y eastus para suscripciones de pago por uso (`ProvisioningDisabled`); la región se cambia con `sql_location`.

Fuera del grupo:

- **Estado de Terraform**: `rg-cloudops-tfstate`, creado por `scripts/bootstrap-state.sh`. Cuesta centavos al mes.
- **Módulos**: la infraestructura de Azure usa los módulos estándar de [terraform-modules-iac](https://github.com/miguelortiz13/terraform-modules-iac) (`v0.4.0` a `v0.6.1` según el módulo): grupo de recursos, identidades, storage, Key Vault, entorno de Container Apps (interno con red privada), API, jobs, Static Web App y Azure SQL gratuito (sin acceso público con red privada). `infra/terraform/moved.tf` trasladó el estado de los recursos ya desplegados sin recrearlos.
- **Imagen del API**: pública en GitHub Container Registry (`ghcr.io/miguelortiz13/cloudops-copilot-api`), construida por la CI. Sin costo y sin credenciales para descargarla.

```mermaid
flowchart LR
    U[Usuario] -->|login MSAL| ENTRA[Entra ID]
    U --> SWA[stapp-cloudops-dev<br/>Static Web App Free]
    SWA -->|token access_as_user| CA[ca-cloudops-dev-api<br/>Container App 0-1 réplicas]
    CA -->|monta /data| FS[(stcloudopsdevdata<br/>File Share)]
    CA -. identidad administrada .-> ID[id-cloudops-dev]
    ID -->|Reader| SUBS[(Suscripciones observadas)]
    ID -->|Storage Blob Data Reader| TFS[(Cuentas de estados)]
    GHCR[(GHCR público)] -->|imagen| CA
    ID -->|usuario de Entra ID| SQL[(sqldb-cloudops-dev<br/>Azure SQL gratuita)]
```

## Por qué Container Apps

| Opción | Costo fijo mensual | Notas |
|---|---|---|
| App Service B1 | ~13 USD | Siempre encendido |
| App Service F1 | 0 | 60 min de CPU al día, sin montar Azure Files |
| Functions Flex Consumption | ~0 | Requiere adaptar FastAPI y no admite hilos en segundo plano |
| **Container Apps (consumo)** | **0** | Escala a cero, monta Azure Files, imagen Docker estándar |

El costo de escalar a cero es el **arranque en frío**: la primera petición tras un rato sin uso tarda unos segundos en levantar el contenedor. La caché de costos persistida en `/data` evita que cada arranque consuma la cuota de Cost Management.

## Permisos

### Quien despliega

- `Owner` (o `Contributor` + `User Access Administrator`) sobre la suscripción de despliegue y sobre las suscripciones observadas, porque Terraform crea asignaciones de rol.
- Permiso para crear app registrations en Entra ID; un usuario normal lo tiene por defecto.

### La plataforma (identidad administrada `id-<base>`)

| Rol | Alcance | Para |
|---|---|---|
| `Reader` | Cada suscripción de `observed_subscription_ids` | Inventario, SecOps, IaC y costos con alcance de suscripción |
| `Storage Blob Data Reader` | Cada cuenta de `tfstate_sources` | Cobertura real de IaC |

Ningún rol permite escribir en los recursos observados.

## Paso a paso

### 1. Preparar la suscripción (una sola vez)

```bash
SUBSCRIPTION_ID=<id> ./scripts/bootstrap-state.sh
```

Registra los proveedores (`Microsoft.App`, `Microsoft.Web`...), crea la cuenta del estado, te asigna permisos de datos sobre ella y escribe `infra/terraform/backend.hcl`.

### 2. Variables

```bash
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars
```

Completa:

- la suscripción de despliegue;
- las suscripciones a observar;
- las cuentas de estados de Terraform (incluida la de la propia plataforma, para que se reconozca como gestionada);
- tu nombre en `org_name`.

Las credenciales nunca van en archivos: como variables de entorno (`TF_VAR_gemini_api_key`, `TF_VAR_notify_webhook_url`, `TF_VAR_notify_area_webhooks` con el JSON de los canales por área y `TF_VAR_github_app_private_key` con la llave de la GitHub App). Terraform las guarda en el Key Vault y las apps las leen por referencia. Para los siguientes `apply` se pueden leer del propio Key Vault (`az keyvault secret show`). Si quien aplica es un service principal, `terraform_principal_type = "ServicePrincipal"`.

Opcional:

- **Perfiles por área y equipo** (`profiles_enabled`, `area_members`, `teams`): ver [seguridad](security.md#acceso-por-área-y-por-equipo).
- **Golden paths** (`github_app_id`, `golden_paths` por proyecto): ver [golden paths](modules/golden-paths.md).
- **Red privada** (`private_network = true`): ver [despliegue privado](#despliegue-privado-plan-15).

### 3. Desplegar

Hay dos caminos, con responsabilidades separadas:

| Qué cambia | Cómo se despliega |
|---|---|
| Código (API y panel) | **Automático**: cada merge a `main` dispara el workflow [`cd.yml`](../.github/workflows/cd.yml) |
| Infraestructura (Terraform) | **Manual**: `terraform apply` o `make deploy` |

La separación es deliberada: la identidad del despliegue continuo solo puede actualizar la imagen y el panel dentro del grupo de recursos; no puede asignar roles, crear app registrations ni tocar las suscripciones observadas. Darle esos permisos a un pipeline sería el punto más débil de la plataforma.

#### Despliegue continuo (GitHub Actions)

0. **Qué cambió**: compara el push con el anterior. `backend/` dispara la imagen y el API; `frontend/`, el panel; `backend/migrations/`, la migración. Un cambio en `cd.yml` o un lanzamiento manual despliega todo.
1. **Imagen**: se construye y publica en GHCR con la etiqueta del commit (en los PRs, `pr-N`, sin desplegar); se firma con Cosign y lleva su SBOM.
2. **Migrar la base** (solo con migraciones nuevas): el job del recolector corre con la imagen nueva y `--solo-migrar`; si las migraciones fallan, el API no se despliega.
3. **API**: `az containerapp update` con esa imagen y los jobs con la misma imagen, en paralelo; espera a que la revisión quede aprovisionada y sana.
4. **Panel**: se compila desde el inicio, en paralelo con la imagen, con la configuración de Entra ID y la marca (`APP_NAME`, `ORG_NAME`, `LOGIN_TAGLINE`, opcionales); se publica en la Static Web App después del API si también cambió, y nunca si el API falló.
5. **Prueba de humo**: health 200, API sin token 401, panel 200 y cabecera CSP presente, tras cualquier despliegue.

Se autentica en Azure por OIDC con la identidad `id-cloudops-dev-deploy` ([`cicd.tf`](../infra/terraform/cicd.tf)), sin secretos de larga vida. El ambiente `dev` de GitHub solo acepta despliegues desde `main` y guarda como secretos los IDs de tenant, suscripción e identidad, para que no aparezcan en los logs públicos.

Configuración del ambiente `dev` en GitHub:

| Tipo | Nombre | Valor |
|---|---|---|
| Secreto | `AZURE_CLIENT_ID` | `terraform output -raw deploy_client_id` |
| Secreto | `AZURE_TENANT_ID` / `AZURE_SUBSCRIPTION_ID` | Tenant y suscripción de despliegue |
| Secreto | `VITE_API_URL` / `VITE_AZURE_AD_CLIENT_ID` / `VITE_API_SCOPE` | Outputs `api_url`, `spa_client_id`, `api_scope` |
| Variable | `RESOURCE_GROUP` / `CONTAINER_APP` / `STATIC_WEB_APP` | Nombres de los recursos |
| Variable | `USER_DISPLAY_NAME` | Nombre que muestra el panel |
| Variable | `APP_NAME` / `ORG_NAME` / `LOGIN_TAGLINE` | Opcionales: nombre, organización y lema de la página de inicio de sesión (vacías = valores por defecto) |

#### Despliegue manual

```bash
make deploy                                                    # pide confirmar el plan
AUTO_APPROVE=1 make deploy                                     # sin confirmación
API_IMAGE=ghcr.io/miguelortiz13/cloudops-copilot-api:<commit> make deploy   # una versión concreta
```

`scripts/deploy.sh` aplica Terraform, actualiza la imagen (por defecto, la última de `main`), compila y publica el panel y espera a que el API responda. Terraform ignora la imagen de la Container App después de crearla, para no deshacer lo que despliega el CD.

### 4. Base de datos

Después del primer `terraform apply`, y cada vez que haya migraciones nuevas:

```bash
./scripts/db-bootstrap.sh
```

Abre el firewall solo para tu IP (con red privada, además enciende el acceso público de la base solo mientras corre y lo apaga al salir), aplica las migraciones de Alembic, da acceso a la identidad del API (`CREATE USER ... FROM EXTERNAL PROVIDER` con lectura, escritura y DDL) y vuelve a cerrar el firewall aunque algo falle. Lo ejecuta el administrador de Entra ID del servidor, que es quien aplicó Terraform. No hay usuarios ni contraseñas de SQL.

El CD aplica las migraciones nuevas antes de desplegar el API (y el recolector también puede, porque la identidad tiene DDL), así que este script solo hace falta la primera vez o para cambiar permisos.

El estado se consulta con `GET /api/admin/database` (versión del esquema, filas por tabla y últimas ejecuciones de los recolectores). Despierta la base, así que no forma parte del health check.

### Recolector diario

`caj-cloudops-dev-collector` ejecuta `python -m app.collectors.run` ([sus 18 pasos](flows.md#job-diario-de-recolección)): migraciones, inventario (Azure, AWS y Kubernetes), drift, clasificación, costos (un año la primera vez, después una ventana móvil de 7 días), hallazgos con su ciclo de vida, KPIs, la caché de la visión general de costos, las vistas precalculadas del panel, los reportes, la base de conocimiento de la IA, la verificación de stacks y los avisos. Las dos cachés quedan en el File Share (`/data`) que comparte con el API: el API no precarga nada al arrancar (`COST_WARM_ENABLED=false`) y considera los datos vigentes hasta que termina la siguiente recolección. Cada recolector deja su ejecución en `collector_runs` y el job termina en error si alguno falla.

```bash
# Ejecutarlo ahora (despierta la base: consume cupo durante la hora siguiente)
az containerapp job start -n caj-cloudops-dev-collector -g rg-cloudops-dev
# Historial y logs
az containerapp job execution list -n caj-cloudops-dev-collector -g rg-cloudops-dev -o table
az containerapp job logs show -n caj-cloudops-dev-collector -g rg-cloudops-dev --container main
```

En local: `python -m app.collectors.run [--only inventory,costs]` con `DB_SERVER`/`DB_NAME` (y tu IP en el firewall) o `DATABASE_URL=sqlite:///...`.

### 5. Verificar

```bash
./scripts/smoke-test.sh
```

Obtiene un token con tu sesión de Azure CLI, que está preautorizada en el API (`allow_azure_cli`), recorre los módulos principales y comprueba que una petición sin token reciba `401`.

Después abre la URL del panel (`terraform -chdir=infra/terraform output frontend_url`): aparece la página de inicio de sesión; entra con **Iniciar sesión con Microsoft**. Para salir, el botón de cerrar sesión de la tarjeta de usuario (abajo en la barra lateral).

### Logs

En vivo, o los guardados en `log-cloudops-dev` (30 días):

```bash
az containerapp logs show -g rg-cloudops-dev -n ca-cloudops-dev-api --follow
```

## Despliegue privado (plan 15)

Para un tenant corporativo: `private_network = true` despliega la plataforma sin endpoints públicos salvo Front Door Premium con WAF ([arquitectura](architecture.md#despliegue-privado-plan-15)). Un estado por entorno (`dev`, `qa`, `prod`) con su `backend.hcl` y su `.tfvars`; los ejemplos y los pasos posteriores al primer `apply` (aprobar la conexión de Private Link, imagen del panel con `VITE_API_URL=/`, base de datos y pruebas de humo) están en [`infra/terraform/environments/README.md`](../infra/terraform/environments/README.md).

- **Costo**: Front Door Premium ~330 USD/mes fijo y ~7 USD/mes por endpoint privado; el entorno de Container Apps con el perfil de consumo no tiene cargo fijo.
- **Aceptado** el 14-dic-2026 con un qa efímero en el laboratorio: panel y API por Front Door, API no alcanzable directo, base, storage y Azure OpenAI solo por endpoint privado, recolector y chat funcionando. Se destruyó el mismo día.
- No dejes un `terraform.tfvars` de otro entorno en la carpeta: Terraform lo carga solo y mezcla valores.

## Dar acceso a otra persona

Agrégala al grupo de su rol en `role_members`, con su object id, y vuelve a aplicar:

```hcl
role_members = {
  Admin    = ["<tu object id>"]
  Operator = ["<object id de Ana>"]
  Reader   = ["<object id de Carlos>"]
}
```

Terraform la agrega al grupo de seguridad correspondiente y le da acceso al API y al panel.

Con `profiles_enabled`, además del rol cada persona necesita un grupo de área (`area_members`) o de equipo (`teams`): sin perfil, entra pero no ve datos y puede pedir acceso desde el panel. Sin asignación, Entra ID rechaza el inicio de sesión, tanto en el panel como desde la CLI. Qué permite cada rol está en [seguridad](security.md#autorización-por-rol). Un rol nuevo llega en el siguiente token, así que puede tardar hasta una hora o hasta volver a iniciar sesión.

## Destruir

```bash
make destroy    # pide escribir "destruir"
```

Borra el grupo de recursos (incluidos los datos persistidos), las app registrations y las asignaciones de rol. Se conservan el estado de Terraform y las imágenes en GHCR.

## Microsoft Teams

El bot no se aprovisiona por defecto en esta arquitectura. Ver [integrations/teams.md](integrations/teams.md).
