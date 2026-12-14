# 15. Adaptación a un ecosistema empresarial solo Azure

Plan aparte de las fases 8 y 9: llevar la plataforma de un laboratorio (una suscripción, decenas de recursos, una réplica) a un **producto grande en Azure**: muchos productos y microservicios, **más de 3.000 recursos en varias suscripciones** y microservicios en **AKS**. Este documento no nombra organizaciones ni guarda datos de ningún tenant: la configuración real vive fuera del repositorio público.

## Diagnóstico: qué aguanta y qué no

**Ya escala** (sin cambios de fondo):

| Pieza | Por qué |
|---|---|
| Inventario | Azure Resource Graph con paginación y descubrimiento de todas las suscripciones visibles (`resourcecontainers`), con filtro `AZURE_ALLOWED_SUBSCRIPTIONS`. 3.000 recursos son 3 páginas |
| Acceso por área y equipo | Perfiles, alcance por proyecto/namespace, "Ver como", accesos temporales y revisión trimestral, en el mismo punto de control para API, chat y MCP |
| Kubernetes | Agente de solo lectura por clúster que envía una foto cada 5 minutos (modelo *push*): decenas de clústeres no cambian el diseño |
| Identidad y despliegue | Entra ID, identidad administrada, Terraform con módulos versionados, CI/CD |
| Solicitudes de infraestructura | Flujo con aprobación y PR por proyecto (fase 9) |

**No aguanta esa escala** (los `shortcut:` del código ya lo anotan):

| # | Límite actual | Riesgo con 3.000+ recursos y N suscripciones | Cambio |
|---|---|---|---|
| L1 | **Una réplica** del API y estado en memoria: cupos de IA y MCP, caché de accesos temporales, diagnóstico de incidentes en el proceso | Con 2+ réplicas los cupos y la caché divergen; escalar a cero corta diagnósticos | Estado compartido en la base (o Redis) y diagnósticos en un job; `min_replicas ≥ 2` |
| L2 | **Archivos en `DATA_DIR`** (Azure Files) sin bloqueo: tokens MCP, registro de avisos, trazas, ajustes, SLO | Escrituras concurrentes de varias réplicas y jobs | A tablas de la base |
| L3 | **Costos por suscripción** con la API de consulta de Cost Management | *Throttling* (429) con decenas de suscripciones y datos por recurso | **Exportaciones de costos** (formato FOCUS, diario) a un storage y carga incremental; consulta a nivel de *management group* o cuenta de facturación (EA/MCA) |
| L4 | **Modelo de lectura en memoria**: la lista de recursos y el catálogo filtran en Python sobre todo el inventario | 3.000 aguanta; 10.000+ con filtros y alcance por equipo se vuelve lento | Filtrar y paginar en SQL con índices por suscripción, tipo, tag `Project` y equipo |
| L5 | **Un job diario secuencial** con todos los recolectores | Ventana larga, un fallo atrasa todo | Un job por recolector y por lote de suscripciones, en paralelo; inventario cada hora (Resource Graph es barato), costos diarios |
| L6 | **Base serverless gratuita** (32 GB, pausa automática) | Costo diario por recurso: ~1,1 M filas al año con 3.000 recursos; pausas en horario laboral | General Purpose serverless sin pausa o provisionada, retención definida y particionado por mes |
| L7 | **Creaciones manuales desde el Activity Log** por suscripción | Muchas llamadas; retención de 90 días | `resourcechanges` de Resource Graph (14 días, todas las suscripciones en una consulta) o Activity Log por *diagnostic settings* a un Log Analytics central |
| L8 | **Reglas de seguridad propias** (estilo CIS) | Duplican lo que la empresa ya paga | Leer **Defender for Cloud** y **Azure Policy** desde Resource Graph (`securityresources`, `policyresources`) y dejar las reglas propias para lo que falte |
| L9 | **Alertas de Kubernetes** vía Alertmanager propio | La empresa probablemente usa Azure Monitor (Prometheus administrado, Container Insights) | Ingesta de alertas de Azure Monitor (action group → webhook) y consultas PromQL al Azure Monitor workspace |
| L10 | **Catálogo plano** de servicios | Un producto con decenas de microservicios necesita jerarquía | **Producto → servicio → componentes** (recursos y namespaces), con dueño por tag y por etiqueta de Kubernetes (`app.kubernetes.io/part-of`, `.../name`) |
| L11 | **Golden paths y stacks sobre GitHub** | Muchas empresas Azure usan **Azure DevOps Repos** | Proveedor de repositorios intercambiable: GitHub App o Azure DevOps (identidad administrada o service connection) |
| L12 | **IA con Gemini** | Datos operativos fuera del tenant | **Azure OpenAI** con *private endpoint* y cuota por usuario; el resto del motor no cambia |
| L13 | **Exposición pública** del API, SQL y storage | Normas corporativas: red privada | VNet, *private endpoints*, entorno de Container Apps interno o con Front Door + WAF, Key Vault para todo secreto |

## Dependencias que hay que tener en el tenant destino

| Área | Qué se necesita | Quién lo da |
|---|---|---|
| Jerarquía | *Management groups* con las suscripciones del producto; lista de las que entran | Plataforma / cloud governance |
| Lectura de la nube | Identidad del API con **Reader**, **Monitoring Reader**, **Security Reader** y **Log Analytics Reader** en el *management group* raíz del producto | Owner del MG |
| Costos | **Cost Management Reader** en el MG o lector de la cuenta de facturación (EA/MCA); **exportación diaria** de costos a un storage | Billing / FinOps |
| Entra ID | Registro de las apps (API y SPA) en el tenant, grupos por área y equipo, `GroupMember.Read.All` con consentimiento de administrador | Identidad |
| Kubernetes | Por clúster: el agente (namespace, secreto) o, si existe, acceso de lectura al Azure Monitor workspace; mapa namespace → equipo | Dueños de AKS |
| Seguridad | Defender for Cloud habilitado (planes en uso) y asignaciones de Azure Policy | Seguridad |
| Repositorios | GitHub (App) o Azure DevOps (proyecto, permisos para crear ramas y PR) por producto | DevOps |
| IA | Recurso de Azure OpenAI con cuota del modelo elegido y *private endpoint* | Plataforma / IA |
| Avisos | Webhooks de Teams (Workflows) por área | Cada área |
| Red | VNet y subred para Container Apps, DNS privado, reglas de salida a `management.azure.com`, `graph.microsoft.com` y el repositorio | Redes |
| Repositorio de la plataforma | **Copia privada** (fork interno) para la configuración de la empresa: este repositorio es público | Plataforma |

## Plan por etapas

| # | Etapa | Entregable | Aceptación |
|---|---|---|---|
| A0 | **Medir antes de cambiar** | Generador de datos sintéticos (5.000 y 15.000 recursos, 30 suscripciones, 10 clústeres, 50 servicios) y prueba de carga del API (k6 o Locust) | Línea base de p95 por endpoint, memoria del API y duración de cada recolector |
| A1 | **Estado compartido y varias réplicas** (L1, L2) | Cupos, cachés, tokens MCP, avisos, trazas y ajustes en la base; diagnósticos en un job | 3 réplicas con resultados idénticos; ningún archivo escrito en `DATA_DIR` salvo exportaciones |
| A2 | **Lectura en SQL** (L4, L6) | Filtros, alcance y paginación en la base; índices; retención y tier de base | p95 < 1 s en *Recursos*, *Servicios* y *Hallazgos* con 15.000 recursos |
| A3 | **Recolección a escala** (L3, L5, L7) | Jobs paralelos por recolector y lote; inventario por hora; costos desde exportaciones; cambios desde `resourcechanges` | Recolección completa < 30 min con 30 suscripciones; sin 429 de Cost Management |
| A4 | **Fuentes corporativas** (L8, L9) | Defender for Cloud y Azure Policy como hallazgos; alertas de Azure Monitor como incidentes; PromQL al workspace | Hallazgos y alertas existentes aparecen sin reglas duplicadas |
| A5 | **Producto y microservicios** (L10) | Jerarquía producto → servicio → componentes; dueños por tag y etiqueta; scorecards por producto | Cada microservicio de AKS aparece en su producto con su equipo |
| A6 | **Repositorios y stacks** (L11 + fase 9) | Proveedor Azure DevOps para PRs y checks; stacks de la fase 9 sobre el mismo proveedor | Una solicitud aprobada abre el PR en Azure DevOps con su check |
| A7 | **Despliegue corporativo** (L12, L13) | Terraform del entorno privado (VNet, private endpoints, Front Door/WAF), Azure OpenAI, entornos dev/qa/prod de la plataforma | Sin endpoints públicos salvo el de entrada; pruebas de humo en qa |
| A8 | **Piloto** | Un producto y sus suscripciones, dos áreas y dos equipos | Un mes de uso con la revisión de accesos y las solicitudes en marcha |

A0 va primero: los números deciden si A2 y A3 se adelantan o se recortan.

## Resultados de la A0 (2-dic-2026)

Herramientas en [`backend/perf/`](../../backend/perf/) y números en [`docs/perf/a0-linea-base.md`](../perf/a0-linea-base.md): 5.000 y 15.000 recursos en 30 suscripciones, 10 usuarios concurrentes, un proceso uvicorn como en producción (SQLite y disco local: los tiempos absolutos en Azure SQL y Azure Files serán mayores).

**Conclusión: hoy la plataforma no soporta 3.000+ recursos con varios usuarios a la vez.** No por la recolección, que escala bien, sino por cuatro defectos del API que se corrigen sin cambiar la arquitectura:

| # | Defecto | Evidencia | Corrección (antes de A1) |
|---|---|---|---|
| D1 | **Catálogo de servicios O(servicios × recursos)** sin caché: carga todos los recursos como objetos en cada visita | *Servicios* > 60 s con 5.000 recursos; 5 errores 500 | Agrupar recursos por proyecto y namespace una vez; precalcular en el modelo de lectura |
| D2 | **Mis pendientes** lee todos los hallazgos abiertos con las tags de su recurso en cada visita | 18 s (5.000) → 58 s (15.000) | Filtrar en SQL lo que es de la persona; el resto, del modelo de lectura |
| D3 | **Un endpoint lento tumba todos**: un solo proceso, el *threadpool* se llena y el **pool de conexiones** (5 + 10, por defecto) se agota | Con 15.000, después de *Servicios* todo da *timeout*, incluso lo que tardaba 80 ms | Pool dimensionado y con espera corta, tiempo máximo por consulta, varios *workers* |
| D4 | **Vistas JSON enteras** (inventario de 10 MB) leídas y serializadas por petición; memoria del API 99 → **688 MB** | *Informe de inventario*, *Activos clasificados*, *Valor*: 3,5–4,5 s con 5.000 | Paginar y filtrar en SQL (A2); no devolver el inventario completo |

**Lo que sí escala**: inventario, clasificación y hallazgos (≤ 2 s con 15.000), la lista paginada de recursos (≤ 1,7 s p95 con 15.000) y el alcance por equipo (≤ 125 ms por petición con 15.000). **Costos** tarda 52 s con 316.000 filas: aceptable en un job, pero confirma que con datos reales hay que pasar a exportaciones (L3).

**Corrección de la medición (SQL Server)**: la primera línea base usó SQLite, que con varios hilos se degrada por sí solo (8 ms → 3,3 s la misma consulta con `sqlite3` puro). La línea base válida es la de SQL Server 2022 en Docker, el mismo motor que Azure SQL: [`a0-linea-base-sqlserver.md`](../perf/a0-linea-base-sqlserver.md). Con él aparece además el costo real de la recolección: **costos 7,3 min** con 15.000 recursos, por insertar fila por fila.

### Después de D1, D2 y D3 (SQL Server, 10 concurrentes, p50)

| | 5.000 antes → después | 15.000 antes → después |
|---|---|---|
| *Servicios* (D1) | 30 s → **1,3 s** | > 60 s (todas con *timeout*) → **3,7 s** |
| *Mis pendientes* (D2) | 5 s → **0,6 s** | 15 s → **0,7 s** |
| *Estadísticas de incidentes* (cascada) | 0,46 s → 0,44 s | 28 s → **1,4 s** |
| Recolector de costos (D3) | 158 s → **40 s** | 435 s → **52 s** |

Detalle en [`a0-despues-d1-d2-sqlserver.md`](../perf/a0-despues-d1-d2-sqlserver.md). D3 dejó además el pool configurable (`DB_POOL_SIZE` 10, `DB_POOL_MAX_OVERFLOW` 20, `DB_POOL_TIMEOUT_SECONDS` 10), 503 con `Retry-After` cuando se agota, y las cargas masivas con el `executemany` del driver (`use_insertmanyvalues=False`, 6,6 s → 1,0 s por 10.000 filas).

**Lo que sigue lento** (va a A2): *Activos clasificados* (8,5 s) e *Informe de inventario* (6,5 s) devuelven 9–10 MB; *Hallazgos* (3,4 s) devuelve todos sin paginar (2,6 MB); el resto de los recolectores (inventario, clasificación, hallazgos: 28–36 s con 15.000) todavía escribe fila por fila con el ORM.

**Orden decidido**: D1, D2 y D3 primero (son días, no semanas) y se repite la medición; después A1 (estado compartido) y A2 (lectura en SQL), que absorbe D4.

## Resultado de la A1 (3-dic-2026)

**Aceptación cumplida** con [`perf/replicas.py`](../../backend/perf/replicas.py): tres procesos del API sobre el mismo SQL Server y el mismo `DATA_DIR` comparten tokens MCP, cupo por token (la sexta llamada se rechaza en la réplica que sea) y revocación (rige al instante en las tres).

| Estado | Antes | Ahora |
|---|---|---|
| Tokens MCP | `tokens.json`, reescrito en cada uso | Tabla `mcp_tokens`; revocar es una actualización condicional; el archivo previo se importa solo |
| Cupos de IA y MCP | En memoria de cada réplica (N réplicas = N veces el cupo) | Tabla `usage_marks` (marca por uso, ventana de hora y día); sin base, en memoria |
| Registros de avisos y trazas | Un archivo por mes, agregado por todos | Un archivo por escritor (`AAAA-MM.<réplica o job>.jsonl`); la lectura los junta, sin despertar la base |
| Réplicas del API | Fijas en 0–1 | `api_min_replicas` y `api_max_replicas` en Terraform (por defecto 0–1: laboratorio) |

**Límites que quedan, a propósito**:
- *Ajustes y silencios* siguen en `ajustes.json` con escritura atómica: dos guardados humanos al mismo instante desde réplicas distintas pueden perder uno. Pasarlos a la base despertaría la base serverless cada 10 minutos (k8s-watch lee los silencios); se revisa con L6 (base sin pausa).
- *Cachés por réplica* (catálogo 60 s, accesos temporales 60 s, membresía de Entra ID 10 min): un cambio tarda hasta ese tiempo en verse en otra réplica.
- *Diagnóstico de incidentes* sigue en el proceso del API tras responder: con `api_min_replicas ≥ 2` el riesgo de perderlo baja (ya no escala a cero); moverlo a una cola queda para A4, junto con las alertas de Azure Monitor.

## Resultado de la A2 (3-dic-2026)

**Aceptación cumplida** con 15.000 recursos en SQL Server y 10 usuarios concurrentes ([`a2-sqlserver-15000-final.md`](../perf/a2-sqlserver-15000-final.md)):

| p95 | Antes de A2 | Después |
|---|---|---|
| *Recursos* | 1,7 s | **0,27 s** |
| *Servicios* | 3,7 s | **0,13 s** |
| *Hallazgos* | 6,1 s (2,6 MB) | **0,23 s** (97 KB) |
| *Informe de inventario* | 7,3 s (8,9 MB) | 0,08 s (13 KB) |
| *Activos clasificados* | 10,1 s (9,8 MB) | 1,6 s (34 KB) |
| Memoria del API tras la carga | 576 MB | 322 MB |

Qué cambió: cada vista del modelo de lectura se parsea **una vez por recolección** (antes, por petición, 10 MB desde el File Share); *Hallazgos* y *Activos clasificados* se **filtran y paginan en el servidor** con las cifras del alcance; el *Informe de inventario* ya no manda la lista de recursos; *Servicios* reusa el listado evaluado 60 s por alcance.

*Activos clasificados*: aislado responde en 60–90 ms con 10 concurrentes (también tras cargar todas las vistas y tras la fase en frío); el 1,6 s de la corrida completa no se reprodujo. Queda a observar en el piloto (A8).

Se decidió **no** mover estas lecturas a consultas SQL: con la vista precalculada en memoria, filtrar 15.000 elementos cuesta milisegundos y no despierta la base. SQL vuelve a ser la opción si un tenant supera ~100.000 recursos (memoria por réplica).

## Resultado de la A3 (3-dic-2026)

**Aceptación cumplida**: 15.000 recursos en 30 suscripciones sobre SQL Server, con los recolectores reales ([`perf/recoleccion.py`](../../backend/perf/recoleccion.py)); solo el trabajo de la plataforma, sin la latencia de Azure:

| Paso | Línea base (A0) | Primera carga | Un día después |
|---|---|---|---|
| inventory | 36 s | 4,7 s | 4,1 s |
| classification | 28 s | 4,2 s | 1,6 s |
| costs | 435 s | 53 s | 31 s |
| findings | 35 s | 0,9 s | 2,3 s |
| readmodel | 8 s | 9,9 s | 8,9 s |
| **Total** | **9 min** | **73 s** | **48 s** |

Con la latencia de Azure (unas 15 páginas de Resource Graph y ~10 MB comprimidos de exportación al mes) se estima en **~5 min**, muy por debajo de los 30 del objetivo.

Qué cambió:
- **Cargas masivas** con el `executemany` del driver (D3) y los **hallazgos nuevos en tres operaciones** en vez de dos viajes por hallazgo.
- **Costos desde exportaciones FOCUS** (L3): `cost_export_url` en Terraform; sin consultas por suscripción, sin 429. Sin la variable, la consulta de siempre.
- **Inventario por hora** opcional (`inventory_cron`, job aparte con inventario, clasificación y vistas).
- **L7 ya estaba resuelto**: los creadores salen de `resourcechanges` de Resource Graph (una consulta para todas las suscripciones), no del Activity Log.

**No se partió el job diario en jobs paralelos por lote (L5)**: con Resource Graph y exportaciones la recolección no depende del número de suscripciones y tarda minutos; se revisa si el piloto lo pide.

## Resultado de la A4 (3-dic-2026)

**Aceptación cumplida**: hallazgos y alertas que la empresa ya tiene entran sin reglas duplicadas.

- **Azure Policy y Defender for Cloud como hallazgos** (L8): `findings_external_sources` en Terraform. Probado contra una suscripción real: **36 recursos no conformes, 30 reglas con su nombre** ("Microsoft Defender for Storage should be enabled"…). Las dos consultas KQL se validaron contra Resource Graph; Defender no estaba habilitado en esa suscripción, así que su lectura se probó con datos simulados.
- **Duplicados**: la iniciativa de Defender no entra por Policy si Defender ya reporta esa suscripción. El primer intento la descartaba siempre y, en la suscripción real (sin Defender), perdía los 36: se corrigió por suscripción.
- **Azure Monitor como incidentes** (L9): `POST /api/alerts/azure-monitor` con el Common Alert Schema, la misma ingesta que Alertmanager; URL con token en `terraform output azure_monitor_webhook_url`.

**Pendiente**: consultas PromQL al Azure Monitor workspace para el diagnóstico (hoy el diagnóstico usa el agente de Kubernetes), y mover el diagnóstico a una cola si el volumen de alertas lo pide.

## Resultado de la A5 (3-dic-2026)

**Aceptación cumplida** (con datos simulados): cada microservicio de AKS aparece en su producto con su equipo, registrado o descubierto.

- **Agente 1.4.0**: envía de cada workload solo `app.kubernetes.io/part-of`, `name`, `component`, `owner` y `team` (nunca todas las etiquetas); el inventario las guarda como las tags `Product`, `Service`, `Component` y `Owner` que ya usan los recursos de nube.
- **Servicio con producto** (migración 0017): reúne lo que lleva su nombre en la tag `Service`, en uno o varios namespaces y en la nube, sin mezclar productos.
- **`GET /api/activos/productos`** y *Por producto* en el panel: servicios con su madurez y microservicios descubiertos con su equipo, para registrarlos con un clic; para un equipo, solo lo suyo.

**Para el piloto**: actualizar el agente en cada clúster (`kubectl apply -k k8s-agent/`) y acordar con los equipos la convención de etiquetas; lo que no la siga sigue entrando por namespace o tag `Project`.

## Resultado de la A6 (3-dic-2026)

**Aceptación cumplida** (contra el API de Azure DevOps simulado): una solicitud aprobada de un proyecto en Azure DevOps abre su PR allí con su check.

- [`azure_devops.py`](../../backend/app/services/azure_devops.py): la misma interfaz que la GitHub App (abrir el PR con un commit sobre la rama base, revisarlo, publicar el check), con la **identidad administrada** y sin PAT; si el PR falla se borra la rama; con `private = true` verifica que el proyecto sea privado.
- El proveedor sale del formato del repositorio: `dueño/repo` es GitHub y `org/proyecto/repo` es Azure DevOps, también para las solicitudes ya guardadas.
- El check `cloudops/guardrails` va como estado del commit: una política de rama puede exigirlo.

**Para el piloto**: dar de alta la identidad del API en la organización (Basic, *Contribute* y *Contribute to pull requests*) y probar un PR real; no hay una organización de Azure DevOps disponible para probarlo aquí.

## Resultado de la A7 (12-dic-2026)

**Aceptada (14-dic-2026)** con un qa efímero en la suscripción del laboratorio (estado propio `cloudops-qa.tfstate`, 72 recursos, desplegado unas horas y destruido):

- Front Door sirve el panel (`/`) y el API (`/api`), con y sin token; el API no se alcanza directo (entorno interno).
- Base, storage y Azure OpenAI con acceso público apagado; desde dentro, el recolector corre bien, el API lee la base (51 recursos) y el chat responde con Azure OpenAI, todo por endpoint privado.
- Lo que salió y se corrigió: el job del recolector se creaba antes del storage del entorno y la deriva de `workload_profile_name` en cada plan (módulos v0.6.1); el panel en contenedor no tenía login (`Dockerfile`); `scripts/db-bootstrap.sh` no servía con la base privada (ahora enciende el acceso público solo mientras corre).
- Planes de dev y qa sin cambios con los módulos v0.6.1.

- **`private_network = true`** ([`privado.tf`](../../infra/terraform/privado.tf)): VNet con subred delegada a Container Apps y subred de endpoints; zonas DNS privadas; **entorno de Container Apps interno** (workload profiles de consumo) donde corren API, jobs y el **panel como contenedor**; **base, storage y Azure OpenAI solo por endpoint privado** (acceso público apagado); **Front Door Premium con WAF** (reglas administradas DRS 2.1 y bots) como **única entrada**, por Private Link al entorno: `/api` y `/mcp` al API, el resto al panel, en la misma dirección (sin CORS; el panel se construye con `VITE_API_URL=/`).
- **Azure OpenAI** (`openai = { location = ... }`): cuenta sin claves (solo Entra ID), despliegue de chat y de embeddings, rol *Cognitive Services OpenAI User* para la identidad del API; el backend tiene el proveedor [`azure_openai.py`](../../backend/app/llm/azure_openai.py) (REST, identidad administrada, herramientas y embeddings) y la base de conocimiento ya no mezcla vectores de modelos distintos.
- **Entornos dev, qa y prod**: un estado por entorno y ejemplos en [`infra/terraform/environments/`](../../infra/terraform/environments/) (qa con WAF en *Detection*, prod en *Prevention*, réplicas y modelo por entorno).
- Con `private_network = false` (el laboratorio) no se crea nada nuevo; el único cambio de estado es mover el Static Web App a `module.web[0]` (bloque `moved`).

**Para el tenant corporativo**: las mismas pruebas de humo de [`environments/README.md`](../../infra/terraform/environments/README.md). Costo a tener en cuenta: Front Door Premium (~330 USD/mes fijo) y los endpoints privados (~7 USD/mes cada uno).

**Deuda saldada (14-dic)**: el entorno interno (con workload profiles) y la base sin acceso público son opciones de `terraform-modules-iac` v0.6.0; `module.cae` pasa a interno con red privada (antes se creaba un segundo entorno) y el plan de dev no cambia. La imagen del panel recibe también el inicio de sesión (`VITE_AZURE_AD_*`, `VITE_API_SCOPE`).

## Cómo se trabaja este plan

- Todo en la rama **`develop`**, con commits directos y sin PR: `ci.yml` y `cd.yml` solo corren en `push` a `main` y en *pull requests*, así que trabajar en `develop` no dispara workflows ni despliegues.
- Las pruebas se corren localmente antes de cada commit: `pytest`, `vitest`, `terraform validate` y los E2E en el contenedor de Playwright (los mismos de la CI).
- Se integra a `main` **por etapas**, con un solo PR `develop → main` por etapa: corre la CI una vez y se despliega una vez. Antes de cada PR se trae `main` a `develop` para que no haya sorpresas.
- Las migraciones se acumulan en orden en `develop` y se aplican juntas al desplegar.

## Decisiones

**Tomadas (14-dic-2026)**

- **Repositorios: GitHub.** Los PRs de las solicitudes y los checks siguen por la GitHub App. El proveedor de Azure DevOps (A6) queda construido pero en pausa: no se prueba ni se amplía por ahora.
- **Una sola empresa**: la plataforma se adapta a una organización; su equipo seguirá haciendo cambios de su lado.
- El tenant corporativo (A7 real) y el piloto (A8) esperan; se validan después.

**Abiertas**: se responden con la [consulta al tenant corporativo](15-consulta-tenant-corporativo.md), que un agente corre con permisos de lectura en la sesión de la empresa.

1. ~~Repositorios del producto~~ (GitHub).
2. **Facturación**: ¿EA, MCA o pago por uso? Define el scope de las exportaciones de costos.
3. **Kubernetes**: ¿Prometheus administrado / Container Insights ya en uso, o el agente propio?
4. **Red**: ¿la plataforma debe ser solo privada (VPN/ExpressRoute) o con entrada pública detrás de Front Door?
5. **Volumen**: número real de suscripciones, clústeres, equipos y microservicios, para dimensionar A0.
