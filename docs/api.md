# API

La especificación OpenAPI completa y navegable está en `/docs` (Swagger) y `/redoc` del backend. Este documento resume los endpoints por módulo.

**Autenticación:** con `AUTH_ENABLED=true`, todas las rutas exigen `Authorization: Bearer <token de Entra ID>` salvo las marcadas como públicas. Ver [security.md](security.md).

**Perfiles (plan 13):** además del rol (lector, operador, administrador), cada usuario tiene un perfil de área (soporte, seguridad, cumplimiento, finops, plataforma, dirección) o de equipo. Un perfil sin acceso a un dominio recibe 403 (`Tu perfil no incluye esta sección`); un perfil de equipo ve solo sus recursos, hallazgos, incidentes y solicitudes, también por el chat y por MCP. Las reglas están en `app/core/acceso.py`.

**Scope:** la mayoría de endpoints aceptan `subscriptionIds` (lista vacía = todas las suscripciones visibles, filtradas por `AZURE_ALLOWED_SUBSCRIPTIONS`).

## Inventario y gobernanza

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/inventory/health` | **Pública.** Estado de la conexión con Azure; nunca expone secretos |
| `GET` | `/api/inventory/subscriptions` | Suscripciones accesibles por la identidad de la plataforma |
| `POST` | `/api/inventory/resources` | Recursos paginados y filtrados, con datos de gobernanza normalizados |
| `POST` | `/api/inventory/summary` | KPIs y distribuciones (registra además el punto histórico del día) |
| `POST` | `/api/inventory/tag-compliance` | Matriz de cumplimiento de las tags obligatorias |
| `POST` | `/api/inventory/history` | Serie histórica de KPIs y deltas del período |
| `POST` | `/api/inventory/manual-creations` | Recursos creados a mano según el historial de cambios (ventana ~14 días) |
| `POST` | `/api/inventory/export` | CSV UTF-8 con BOM generado en memoria |
| `GET` | `/api/inventory/snapshots` | Snapshots del pipeline de inventario |
| `GET` | `/api/inventory/download/{filename}` | Descarga de un snapshot o del Excel maestro |

Ejemplo:

```bash
curl -s -X POST localhost:8000/api/inventory/resources \
  -H 'Content-Type: application/json' \
  -d '{"subscriptionIds": [], "page": 1, "pageSize": 25,
       "filters": {"onlyNonCompliant": true}}'
```

## Cumplimiento

Detalle en [modules/compliance.md](modules/compliance.md). Leen de la base (vista precalculada por el recolector); sin base responden 503.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/compliance` | Estado de cada control de CIS Azure 2.0.0 e ISO 27001:2022 con su evidencia, y catálogo de reglas |
| `GET` | `/api/compliance/assets` | Activos con clasificación ISO, tríada C-I-D, custodio y hallazgos activos |
| `GET` | `/api/compliance/assets/export` | El inventario clasificado en CSV |
| `POST` | `/api/compliance/assets/classification` | **Operador.** Clasificación manual con motivo (auditada) |
| `POST` | `/api/compliance/assets/classification/restore` | **Operador.** Vuelve a la clasificación automática (auditada) |

## Administración

Solo para el rol administrador. Abren la base (la despiertan si estaba pausada): se consultan cuando alguien los pide, nunca desde una sonda.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/admin/audit` | Últimas acciones auditadas |
| `GET` | `/api/admin/accounts` | Cuentas conectadas por proveedor: visibles en la última recolección, permiso de costos (con permiso, sin permiso, falló), recursos, hallazgos activos y gasto de 30 días; capacidades del proveedor con el motivo de las que faltan, e identidad con la que se conecta |
| `GET` | `/api/admin/database` | Versión del esquema, filas por tabla y últimas ejecuciones de los recolectores |

## FinOps

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/finops/costs` | Visión global: totales de 30 días vs. los 30 anteriores, mes en curso, proyección, serie diaria de 60 días, desgloses por suscripción, grupo, servicio, región y tags, y ranking de recursos |
| `GET` | `/api/finops/report` | Reporte completo: huérfanos, showback, anomalías, presupuestos, right-sizing, cobertura de costo |
| `GET` | `/api/finops/warm-status` | Estado de la precarga de costos en segundo plano |
| `GET` | `/api/finops/details` | *Heredado.* Conteos básicos de huérfanos |

## SecOps

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/secops/report` | Hallazgos clasificados por severidad |
| `GET` | `/api/secops/exposure` | Hallazgos priorizados por severidad y gasto expuesto |
| `GET` | `/api/secops/details` | *Heredado.* Conteos básicos de NSG y recursos fallidos |

## IaC

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/iac/generate` | Genera `main.tf`, `providers.tf` (con `import {}`), `variables.tf`, `outputs.tf`, `terraform.tfvars` y `backend.hcl` para un recurso |
| `POST` | `/api/iac/terraform-coverage` | Cobertura real de Terraform leída de los estados, con ids obsoletos |

## Agentes de IA

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/chat` | Pregunta a un agente: `{"message", "agent_type": "inventory\|finops\|secops", "subscriptions"}`. La respuesta indica `mode` (IA o reglas) |

## Kubernetes SRE

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/k8s/clusters` | Clústeres que reportan con el agente: distribución, versión, nodos, pods, salud y antigüedad de la foto |
| `GET` | `/api/k8s/clusters/{nombre}` | Detalle desde la última foto: incidencias, nodos, cargas, pods con problemas y eventos de advertencia |
| `POST` | `/api/k8s/chat` | **Operador.** Chat del agente SRE sobre la última foto del clúster (`clusterName` opcional) |

## Historia, hallazgos y reportes (desde la base)

Responden desde las vistas que deja el job ([modelo de datos](data-model.md#lecturas-sin-abrir-la-base)). Sin base configurada, o con la base pausada por agotar el cupo gratuito, responden `503` y el panel vuelve a las vistas en vivo. `accounts` es el filtro del panel: uids separados por coma (vacío = todas).

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/accounts` | Cuentas de todas las nubes para el filtro del panel |
| `GET` | `/api/history/costs?period=&accounts=` | Costos por periodo (`7d`, `30d`, `90d`, `mtd`, `last_month`): total, comparación, serie diaria, por servicio, cuenta, recurso y mes |
| `GET` | `/api/history/kpis?days=` | KPIs de gobernanza de 7 a 400 días |
| `GET` | `/api/findings` | Hallazgos de todas las nubes con su estado |
| `GET` | `/api/findings/{id}/events` | Historia de un hallazgo |
| `POST` | `/api/findings/{id}/status` | **Operador.** Asumir, aceptar con vencimiento o reabrir; queda auditado |
| `GET` | `/api/inventory/report` | Inventario multinube por cuenta, tipo y región, con gasto y cobertura de Terraform |
| `GET` | `/api/inventory/report/export?accounts=` | El mismo inventario en CSV |
| `GET` | `/api/reports/monthly?month=AAAA-MM` | Reporte ejecutivo del mes en PDF ([avisos y reportes](modules/notifications-reports.md)) |

## Incidentes

Ver [incidentes](modules/incidents.md#api): `POST /api/alerts/alertmanager` y `POST /api/alerts/azure-monitor` (públicas con su propio token; la segunda recibe el Common Alert Schema de un action group, plan 15 A4), `GET /api/incidents`, `GET /api/incidents/{id}`, `GET /api/incidents/stats`, las acciones de gestión (`status`, `assign`, `notes`, `rediagnose`, `postmortem`, `feedback`), los silencios (`/api/silences`) y los ajustes (`/api/settings/incidents`).

## Inicio

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/me` | Usuario, rol, perfiles, equipos y permisos efectivos; el panel lo usa para mostrar solo lo que corresponde |
| `GET` | `/api/inicio/pendientes` | Lo que espera a quien consulta, por urgencia y con el porqué |
| `POST` | `/api/inicio/pendientes/priorizar` | La IA propone por dónde empezar (agrupa pendientes de la misma causa). Cuenta contra el cupo de IA |
| `GET` | `/api/inicio/valor` | Tablero de valor: indicadores de operación por semana, ahorro realizado y evals |
| `GET` | `/api/inicio/cambios` | Cambios recientes en la nube |

## Activos

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/activos/recursos` | Recursos de todas las nubes (caché del inventario), ordenados por gasto |
| `GET` | `/api/activos/ficha` | Ficha única de un recurso: inventario, gasto, hallazgos, clasificación, incidentes y línea de tiempo |
| `POST` | `/api/activos/ficha/explicacion` | La IA explica el recurso (qué es, costo, riesgos). Cuenta contra el cupo |
| `GET` | `/api/activos/drift` | Recursos borrados fuera de Terraform y tags cambiadas a mano |
| `GET` | `/api/activos/kubernetes/{nombre}/historial` | Incidencias del clúster con inicio, fin y duración |
| `GET` | `/api/activos/servicios` | Catálogo de servicios con su puntaje, y proyectos y namespaces sin servicio |
| `POST` / `PUT` / `DELETE` | `/api/activos/servicios[/{slug}]` | Alta, cambio y baja de un servicio del catálogo (no toca recursos) |
| `GET` | `/api/activos/servicios/{slug}` | Ficha del servicio: scorecard, recursos, gasto, hallazgos, incidentes y SLO |
| `GET` | `/api/activos/productos` | Producto → servicios y microservicios descubiertos por etiquetas, con su dueño |

### Pedir infraestructura (golden paths y stacks)

Ver [golden paths](modules/golden-paths.md). Cada solicitud aprobada abre un PR en el repositorio del proyecto con el check `cloudops/guardrails`.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/activos/golden-paths` | Qué puede pedir quien consulta (complementos, stacks, presupuesto) y las solicitudes de su alcance con el estado del PR |
| `GET` | `/api/activos/golden-paths/vista` | Vista previa de un complemento: recursos, costo, guardrails, cupo, aprobador y Terraform. No escribe nada |
| `POST` | `/api/activos/golden-paths/vista-stack` | Vista previa de un stack nuevo o de un cambio: recursos, costo (y su delta), diff y si se aprueba solo |
| `POST` | `/api/activos/golden-paths` | Registra una solicitud: `complemento`, `especial`, `stack`, `cambio` o `baja` (con `manifest` y `parent_id` según el tipo) |
| `GET` | `/api/activos/golden-paths/{id}` | Detalle con línea de tiempo, diff, costo y acciones posibles |
| `POST` | `/api/activos/golden-paths/{id}/aprobar` · `rechazar` · `cambios` · `reintentar` | **Aprobador.** Decide la solicitud o reintenta abrir el PR; una especial lleva fecha de vencimiento (`until`, 90 días por defecto) |
| `POST` | `/api/activos/golden-paths/{id}/comentar` · `reenviar` · `cancelar` | Conversación, reenvío con cambios y cancelación por quien pidió |
| `POST` | `/api/activos/golden-paths/{id}/vincular` | Vincula el PR (y el archivo) de una especial aprobada |

## Riesgo

| Método | Ruta | Descripción |
|---|---|---|
| `GET` / `POST` | `/api/riesgo/excepciones` | Excepciones de control vigentes; crear una hasta `until` (máx. 1 año) con justificación, una por control |
| `DELETE` | `/api/riesgo/excepciones/{id}` | Revoca una excepción |
| `POST` | `/api/riesgo/excepciones/borrador` | La IA redacta la justificación con la evidencia del control. Cuenta contra el cupo |

## Costos (gestión)

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/costos/alertas` | Alertas de costo (anomalías y presupuestos) con su estado |
| `POST` | `/api/costos/alertas/{id}` | Estado (reconocido, resuelto, descartado, reabrir), responsable y nota |
| `POST` | `/api/costos/alertas/{id}/explicacion` | La IA explica la alerta (servicio o recurso que la causa) |
| `POST` | `/api/costos/ahorro/aplicadas` | Marca una oportunidad de ahorro como aplicada; se verifica sola cuando el recurso desaparece |
| `GET` | `/api/costos/ahorro/realizado` | Ahorro aplicado y verificado, y gasto mensual evitado por las bajas |

## Operación

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/notifications` | Lo que publicó el motor de avisos (general y por área) en los últimos días y qué decidió |
| `GET` | `/api/checks` | Chequeos de URLs con su última respuesta (los corre k8s-watch cada 10 minutos) |
| `GET` | `/api/operacion/slos` | SLO por URL: disponibilidad, presupuesto de error y su quema |
| `GET` | `/api/operacion/continuidad` | Cada servicio con su BIA (nivel, RTO, RPO, MTPD) y su estado: sin BIA, documentado o probado |
| `PUT` | `/api/operacion/continuidad/{slug}` | Carga o cambia el BIA de un servicio (operador) |
| `DELETE` | `/api/operacion/continuidad/{slug}` | Quita el BIA de un servicio; el servicio sigue en el catálogo (operador) |
| `GET` | `/api/operacion/evidencia/estado` | Si la bóveda es inmutable y sus contenedores tienen política; piezas guardadas y fallidas |
| `GET` | `/api/operacion/evidencia?servicio=` | Evidencia (de un servicio o toda) con su SHA-256, retención y última verificación |
| `POST` | `/api/operacion/evidencia?tipo=&nombre=&servicio=&descripcion=` | Sube un archivo (cuerpo binario, hasta 25 MB) a la bóveda inmutable (operador) |
| `GET` | `/api/operacion/evidencia/{id}/archivo` | Descarga la pieza (siempre como adjunto; queda en la auditoría) |
| `POST` | `/api/operacion/evidencia/{id}/verificar` | Vuelve a leer la pieza y compara su hash (operador) |
| `GET` | `/api/operacion/bitacora?servicio=` | Bitácora de continuidad, de la más nueva a la más vieja |
| `POST` | `/api/operacion/bitacora` | Agrega una nota, decisión o comunicación; no se edita ni se borra (operador) |
| `POST` | `/api/operacion/continuidad/importar` | Importa el BIA por filas; sin `apply`, vista previa; con un error no guarda nada (operador) |

## Plataforma

| Método | Ruta | Descripción |
|---|---|---|
| `GET` / `PUT` | `/api/settings/k8s/{nombre}` | Ajustes de un clúster: namespaces ignorados, umbrales y si avisa |
| `GET` | `/api/settings-history` | Historial de cambios de los ajustes |
| `POST` | `/api/settings-history/{indice}/undo` | Deshace un cambio de ajustes (queda en el historial) |
| `GET` / `POST` | `/api/accesos` | Accesos temporales por horas: los propios (un administrador ve todos) y pedir uno |
| `POST` | `/api/accesos/{id}/aprobar` · `rechazar` · `revocar` | **Administrador.** Decide o revoca; el acceso vence solo |
| `GET` / `POST` | `/api/accesos/revision` | Revisión trimestral de accesos con los miembros leídos de Entra ID, y su decisión |

## IA y MCP

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/api/ia/resumen` | Llamadas, errores, tokens, costo estimado, latencia y herramientas por dominio |
| `GET` | `/api/ia/trazas[/{id}]` | Trazas recientes y su detalle |
| `GET` | `/api/ia/evals` · `POST /api/ia/evals/ingesta` | Corridas de evals; la semanal de GitHub Actions publica con su token de ingesta |
| `GET` | `/api/ia/conocimiento` · `/buscar` · `POST /reindexar` | Base de conocimiento: fragmentos indexados, búsqueda de prueba y reindexado |
| `GET` / `POST` | `/mcp` | **Servidor MCP** (solo lectura) con token propio: herramientas de inventario, costos, hallazgos, cumplimiento, incidentes y Kubernetes, acotadas al perfil del token |
| `GET` / `POST` / `DELETE` | `/api/ia/mcp/tokens[/{id}]` | **Administrador.** Tokens MCP con perfil (`area:<x>` o `equipo:<x>`) |

## Pipeline de inventario

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/sync` | Lanza el pipeline semanal en segundo plano |
| `GET` | `/api/sync/status` | Estado y log en vivo del pipeline |

## Integraciones

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/teams/webhook` | **Pública** (autenticada con JWT de Bot Framework). Mensajes del bot de Teams |
| `POST` | `/api/integration/test-webhook` | Envía una alerta de prueba (inventario, FinOps o SecOps) a un webhook entrante |

## Heredados y en desuso

Se conservan por compatibilidad con versiones anteriores del panel. Serán retirados (ver [pendientes](roadmap.md#deuda-técnica)).

| Método | Ruta | Reemplazo |
|---|---|---|
| `GET` | `/` | `/api/inventory/health` |
| `GET` | `/api/stats` | `/api/inventory/summary` |
| `GET` | `/api/resources` | `/api/inventory/resources` |
| `GET` | `/api/subscriptions` | `/api/inventory/subscriptions` |
| `GET/POST` | `/api/recommendations*` | Stubs desactivados; devuelven listas vacías |
