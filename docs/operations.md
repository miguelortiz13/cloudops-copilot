# Operación

Cómo se mantiene la plataforma desplegada: qué recursos tiene, qué cuesta y qué hacer en el día a día. El primer despliegue está en [despliegue](deployment.md); todas las variables, en [configuración](configuration.md).

## Recursos desplegados

Todo se crea con Terraform desde `infra/terraform`, en un grupo de recursos por ambiente (`rg-<prefijo>-<ambiente>`). Hoy existe un solo ambiente permanente, `dev`. La variante privada (`qa`/`prod`, plan 15) se probó con un qa efímero el 14-dic-2026 y se destruyó; su configuración privada queda fuera del repositorio para repetir la prueba.

| Recurso | Para qué | Costo/mes |
|---|---|---|
| Container Apps Environment (consumo) | Aloja el API y el job | USD 0 (cupo gratuito) |
| Container App del API | FastAPI, 0 a 1 réplicas, escala a cero | USD 0 |
| Container Apps Job | Job diario de recolección (`collector_cron`) | USD 0 |
| Container Apps Job `k8s-watch` | Avisos de Kubernetes cada 10 minutos (solo con clústeres y webhook) | USD 0 |
| Static Web App Free | Panel React con cabeceras de seguridad | USD 0 |
| Azure SQL, oferta gratuita serverless | Base del modelo canónico; se pausa sola | USD 0 |
| Storage + File Share | Vistas precalculadas, caché de costos, Excel, snapshots, fotos y historia de Kubernetes | Centavos |
| Key Vault | Webhooks, clave del modelo y llave de la GitHub App (por referencia) | Centavos |
| Log Analytics | Logs de API y jobs (0,1 GB/día, 30 días) | USD 0 (cupo gratuito) |
| GitHub App | Abre los PRs de las solicitudes de infraestructura y publica su check | USD 0 |
| Identidades administradas | API y job: Reader sobre el alcance observado y lectura de los estados de Terraform | USD 0 |
| App registrations y grupos de Entra ID | API, panel, federación con AWS; un grupo por rol, y por área y equipo con perfiles | USD 0 |
| Identidad de despliegue (OIDC) | GitHub Actions despliega sin secretos | USD 0 |
| Módulo `aws-onboarding` (en AWS) | Proveedor OIDC de Entra, rol hub de lectura, Resource Explorer, export FOCUS a S3, Athena y Glue | Centavos |
| Imagen | GitHub Container Registry (gratis en repositorios públicos) | USD 0 |

El total medido está por debajo de USD 5 al mes. La propia plataforma vigila su gasto: el presupuesto mensual por nube avisa al 80 % y al 100 % ([avisos](modules/notifications-reports.md)).

## Configuración clave

| Variable de Terraform | Qué define |
|---|---|
| `observed_subscription_ids`, `observed_management_group_ids` | Alcance de Azure que la plataforma lee |
| `aws_account_id`, `aws_region` | Cuenta de gestión de AWS observada |
| `tfstate_sources` | Cuentas de almacenamiento con estados de Terraform |
| `role_members` | Quién es administrador, operador o lector |
| `profiles_enabled`, `area_members`, `teams` | Perfiles por área y alcance por equipo |
| `access_review_enabled` | Permiso de Graph para la revisión trimestral de accesos |
| `mandatory_tags`, `showback_tags` | Esquema de tags de gobernanza y reparto de costos |
| `monthly_budgets_usd` | Presupuesto mensual por nube |
| `notify_webhook_url` | Webhook general de avisos (sensible) |
| `notify_area_webhooks` | Canal por área: soporte, seguridad, cumplimiento, finops, plataforma (sensible) |
| `gemini_api_key`, `gemini_model` | Modelo del chat (sensible) |
| `openai` | Azure OpenAI en lugar de Gemini (sin claves) |
| `github_app_id`, `github_app_private_key`, `golden_paths` | GitHub App y proyectos que piden infraestructura (la llave es sensible) |
| `kubernetes_clusters` | Clústeres con agente (contenedor de fotos y job `k8s-watch`) |
| `private_network`, `waf_mode`, `vnet_address_space` | Variante privada con Front Door (plan 15) |
| `collector_cron` | Hora del job diario (UTC) |

Los valores reales van en `terraform.tfvars`, `perfiles.tfvars` y `backend.hcl`, que git ignora. Los sensibles, siempre como variables de entorno `TF_VAR_*`: Terraform los guarda en Key Vault.

## Día a día

| Tarea | Cómo |
|---|---|
| Desplegar código | Automático al mergear a `main` ([despliegue continuo](flows.md#despliegue-continuo)) |
| Ver si el job corrió bien | Administración → estado de recolectores; o la tabla `collector_runs` |
| Reejecutar el job | `az containerapp job start` sobre el job del recolector |
| Revertir un despliegue | Reactivar la revisión anterior de la Container App |
| Dar acceso a alguien | Agregarlo a `role_members` y a su área o equipo, y aplicar Terraform (agregarlo solo al grupo en el portal no le da acceso). Por unas horas: *Plataforma → Accesos temporales* |
| Revisar accesos cada trimestre | *Plataforma → Accesos temporales → Revisión de accesos*; aparece en *Mis pendientes* |
| Aprobar solicitudes de infraestructura | *Activos → Pedir infraestructura*; las que superan el cupo esperan aprobación y aparecen en *Mis pendientes* |
| Probar los canales de avisos | *Operación → Avisos* muestra lo publicado y qué decidió el motor |
| Restaurar la base | Backups automáticos de Azure SQL (punto en el tiempo); los datos de las nubes se reconstruyen reejecutando el job |
| Sesión de AWS para administrar | Perfil de IAM Identity Center con `aws sso login`. La plataforma no lo usa: entra a AWS por federación |

## Cambios de infraestructura

1. Exporta los valores sensibles: `TF_VAR_notify_webhook_url`, `TF_VAR_notify_area_webhooks`, `TF_VAR_github_app_private_key` y, si se usa, `TF_VAR_gemini_api_key`. Los que ya están en Key Vault se leen de ahí (`az keyvault secret show`). Sin ellos, el apply borra su secreto.
2. `terraform plan` y revisa que solo cambie lo esperado.
3. `terraform apply`.
4. Si cambió la configuración del job, reejecútalo y revisa Administración.
5. Después de un despliegue del CD, vuelve a planear antes de aplicar: el plan anterior quedó viejo.

Si un apply se interrumpe y deja el estado bloqueado, `terraform force-unlock <id>` con el id que muestra el error, y vuelve a aplicar.

## Señales a vigilar

| Señal | Dónde | Qué hacer |
|---|---|---|
| Aviso de recolector caído | Canal de avisos | Ver el error del paso en Administración |
| Paso `parcial` | Administración | Normal si falta un permiso o una cuenta no respondió; revisar el detalle |
| Consumo de la base | Métricas `free_amount_consumed` y `free_amount_remaining` | Si se acerca al cupo, ver las salidas en [infraestructura](plan/05-infraestructura.md#presupuesto-de-cómputo-de-la-base-de-datos) |
| Aviso de presupuesto | Canal de avisos | Revisar el historial de costos por cuenta y servicio |
| Solicitud *incompleta* | *Activos → Pedir infraestructura* | El PR se fusionó pero a las 48 h no aparecen sus recursos: ¿se aplicó Terraform? |
| Excepción de golden path por vencer | Canal de avisos | Renovarla o retirar lo que está fuera del catálogo |
