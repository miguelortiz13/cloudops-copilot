# Modelo de datos

Veintitrés tablas en Azure SQL (oferta gratuita serverless), definidas con SQLAlchemy en [`backend/app/db/models.py`](../backend/app/db/models.py) y migradas con Alembic (`backend/migrations`). El modelo es canónico: la misma tabla guarda Azure y AWS, y el prefijo del `uid` dice de qué nube viene (`azure:sub/…`, `aws:account/…`). La razón está en el [ADR 0007](adr/0007-almacen-de-datos-y-recolectores.md); los costos siguen FOCUS ([ADR 0008](adr/0008-focus-como-modelo-de-costos.md)).

```mermaid
erDiagram
    accounts ||--o{ resources : contiene
    accounts ||--o{ cost_daily : factura
    resources ||--o| asset_classifications : "se clasifica"
    rules ||--o{ findings : detecta
    resources ||--o{ findings : "tiene"
    findings ||--o{ finding_events : historia
    incidents ||--o{ incident_events : "línea de tiempo"
    incidents ||--o{ incident_actions : seguimiento
    golden_path_requests ||--o{ golden_path_events : "línea de tiempo"
    golden_path_requests ||--o{ golden_path_requests : "cambio o baja de"
```

| Tabla | Guarda | Clave y relaciones |
|---|---|---|
| `accounts` | Suscripciones de Azure y cuentas de AWS, con nombre y padre (management group u organización) | `uid` |
| `resources` | Inventario canónico: tipo canónico y nativo, región, grupo, tags, `in_iac_state`, `created_by`, primera y última vez visto, `deleted_at` | `uid`; `account_uid` → `accounts` |
| `cost_daily` | Costo diario por cuenta, recurso y servicio, facturado y efectivo, con moneda y fuente (`query` o `export`) | `account_uid`, `resource_uid` |
| `rules` | Catálogo de reglas: capacidad, severidad por defecto, marcos (CIS, ISO), remediación, detección | `id` (por ejemplo `storage.public-access`) |
| `findings` | Un hallazgo por regla y recurso: severidad, estado, dueño, vencimiento de la aceptación | `rule_id` → `rules`; único por (regla, recurso) |
| `finding_events` | Historia de cada hallazgo: detectado, estado, resuelto, reabierto, vencido; actor y nota | `finding_id` → `findings` |
| `asset_classifications` | Clasificación ISO (confidencialidad, integridad, disponibilidad), custodio y método (automático o manual) | `resource_uid` → `resources` |
| `kpi_daily` | KPIs de gobernanza por día y alcance | día, alcance, métrica |
| `collector_runs` | Cada paso del job: estado (`ok`, `parcial`, `error`), elementos, detalle JSON y error. También guarda la marca de agua de los avisos y el mes del último reporte enviado | `collector` |
| `audit_log` | Acciones de los usuarios: actor, rol, acción, objetivo y resultado | — |
| `incidents` | Incidente: alertas de una fuente agrupadas, severidad, estado, diagnóstico de la IA, responsable, cierre y post-mortem | `key` único por fuente y grupo |
| `incident_events` | Línea de tiempo del incidente: lo que hizo la fuente, el agente y cada persona | `incident_id` → `incidents` |
| `incident_actions` | Acciones de seguimiento del post-mortem, con dueño y fecha de cierre | `incident_id` → `incidents` |
| `cost_events` | Alerta de costo gestionable (anomalía diaria o presupuesto) con estado, responsable, nota y explicación | `key` único |
| `saving_actions` | Ahorro marcado como aplicado; se verifica solo cuando el recurso desaparece del inventario | `resource_uid` |
| `control_exceptions` | Excepción de un control CIS o ISO con justificación y vencimiento (máx. 1 año) | marco + control |
| `services` | Catálogo de servicios: dueño, repo, runbook, chequeo y cómo se reconoce lo suyo (tag `Project`, producto, clúster y namespace) | `slug` |
| `backup_posture` | Postura de respaldo de cada recurso de datos y bóveda (última corrida del paso `respaldo`): protegido, fuente, último respaldo, RPO real, redundancia geográfica, bóveda y política | `resource_uid` |
| `evidence` | Evidencia de continuidad: archivo, SHA-256, contenedor inmutable, retención (2 o 10 años), quién y cuándo, última verificación | `id`; `service_slug` (sin FK: sobrevive al servicio) |
| `continuity_log` | Bitácora de continuidad: notas, decisiones, comunicaciones, evidencia y verificaciones; solo se agrega | `id`; `service_slug`, `evidence_id` → `evidence` |
| `service_continuity` | BIA de cada servicio: nivel, RTO, RPO y MTPD en minutos, sector salud, dependencias, referencias al BIA y al DRP, fecha de revisión | `service_id` → `services` (se borra con el servicio) |
| `golden_path_requests` | Solicitud de infraestructura (complemento, especial, stack, cambio o baja): manifiesto, costo, estado, PR y su check, vencimiento de la especial, verificación y costo real | `parent_id` → la solicitud del stack que cambia o da de baja |
| `golden_path_events` | Línea de tiempo de una solicitud: cada cambio de estado y comentario | `request_id` → `golden_path_requests` |
| `access_grants` | Acceso temporal por horas: perfil, motivo, quién aprueba y vencimiento | — |
| `access_reviews` | Revisión trimestral de accesos: decisión por persona, perfil y trimestre | trimestre + perfil + miembro |
| `mcp_tokens` | Tokens MCP: solo el hash, con su perfil, vencimiento, último uso y revocación | `hash` |
| `usage_marks` | Usos que cuentan contra un cupo (IA por persona, llamadas MCP por token), compartidos entre réplicas | `key` + hora |

Las migraciones van de `0001` a `0019`; el CD las aplica con la imagen nueva antes de desplegar el API (paso *Migrar la base*).

## Lecturas sin abrir la base

Las vistas que el panel usa a diario no tocan la base. Al terminar, el job deja calculadas las vistas por defecto (costos de 30 días, del mes en curso y del anterior; hallazgos; KPIs de 90 días) en el File Share que también monta el API ([`app/readmodel`](../backend/app/readmodel)). El API las sirve hasta la siguiente corrida. Así la base se despierta una vez al día y el consumo queda muy por debajo del cupo gratuito ([cálculo](plan/05-infraestructura.md#presupuesto-de-cómputo-de-la-base-de-datos)).

Solo despiertan la base una consulta fuera de esas vistas (por ejemplo, 90 días de costos), un cambio de estado de un hallazgo o la descarga del reporte mensual.

## Otros datos en el File Share

| Ruta | Contenido | Escribe |
|---|---|---|
| `cost_cache/` | Gasto por recurso para las vistas en vivo de Azure | `CostService` y el paso `costcache` |
| `readmodel/` | Vistas precalculadas del panel | paso `readmodel` |
| `Azure_IaC_Inventario.xlsx` y `snapshots/` | Excel maestro y copias semanales | pipeline de inventario |
| `teams_session.json` | Conversación para reportes proactivos | webhook de Teams |
| `k8s_watch.json` y `k8s_historial/` | Incidencias abiertas y ya avisadas de cada clúster, y su historia con inicio, fin y duración | job `k8s-watch` (cada 10 minutos) |
| `chequeos.json` y `chequeos/` | Última respuesta y serie de cada URL de los chequeos (SLO) | job `k8s-watch` |
| `k8s-<clúster>` (contenedores del storage) | Foto de cada clúster que sube su agente | agente de Kubernetes |

Lo que comparten las réplicas del API (tokens MCP, cupos de IA) vive en la base, no en el File Share (plan 15, A1).
