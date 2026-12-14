# 13. Fase 8 · Acceso por área y self-service para desarrolladores

Hoy hay tres roles jerárquicos (Lector, Operador, Administrador) que dicen **qué se puede hacer**, pero todos ven **todos los datos**. Esta fase separa el acceso por área (soporte, seguridad, cumplimiento, FinOps, desarrollo, plataforma, dirección), limita los datos de cada equipo a lo suyo —también en la IA y el MCP— y convierte la plataforma en un portal interno para desarrolladores: pedir infraestructura por PR con guardrails en vez de tickets.

Escrito el 28-nov-2026. Resumen comentable en Claude Docs ("CloudOps Copilot · Plan de reestructuración por dominios", sección *Fase 8*).

## Modelo de acceso: perfil × alcance

Dos ejes independientes:

- **Perfil** (qué dominios ve una persona y con qué nivel en cada uno): sale de su grupo de Entra ID. Reemplaza al rol único; los tres roles actuales quedan como perfiles predefinidos para no romper a nadie.
- **Alcance** (qué parte de los datos ve dentro de cada dominio): suscripciones o cuentas, clústeres y namespaces, y la tag de equipo de los recursos.

Niveles por dominio: **—** (no lo ve), **ver**, **gestionar** (cambiar estados, responsables, silencios), **aprobar** (excepciones, accesos temporales) y **administrar** (ajustes).

| Perfil | Inicio | Activos | Costos | Riesgo | Operación | Plataforma | Alcance |
|---|---|---|---|---|---|---|---|
| Soporte / NOC | ver | ver | — | ver | gestionar | — | todo |
| Seguridad | ver | ver | — | gestionar | ver | ver auditoría | todo |
| Calidad / Cumplimiento | ver | ver | — | ver; aprobar excepciones | — | ver auditoría y reportes | todo |
| FinOps | ver | ver | gestionar | — | — | ver reportes | todo |
| Desarrollador | ver | ver | ver | ver | gestionar sus servicios | — | su equipo |
| Platform engineer | ver | gestionar | ver | ver | gestionar | administrar | todo |
| Dirección | ver | — | ver | ver | ver | ver reportes | todo |

**Reglas:**

- El alcance se aplica **en el servidor**, en el modelo de lectura y en cada herramienta del agente: el chat, el diagnóstico, el MCP y la búsqueda en la base de conocimiento solo devuelven lo que la persona puede ver. Ocultar menús no alcanza.
- **Separación de funciones**: quien pide una excepción o un acceso temporal no puede aprobarlo; la aprobación queda en la auditoría con las dos personas.
- Los tokens MCP heredan el perfil y el alcance de quien los emite.
- Revisión de accesos: un reporte trimestral por perfil con quién tiene qué, para que cada área confirme.

## Self-service para desarrolladores

La plataforma pasa de observar a **recibir pedidos y resolverlos por PR**, siempre con revisión humana y guardrails automáticos.

| Pieza | Qué le da al desarrollador | Se apoya en |
|---|---|---|
| **Catálogo de servicios** | *Mi servicio*: dueño, repositorio, guardia, SLO, costo, hallazgos, incidentes y despliegues en una ficha | Inventario, costos, hallazgos, incidentes, SLOs |
| **Scorecards de madurez** | Puntaje por servicio: en Terraform, con SLO, runbook, alertas, sin críticos, tags completas | Las mismas fuentes; el tablero de valor por equipo |
| **Golden paths** | Formularios "crear servicio", "base de datos", "cola", "ambiente" que generan un **PR de Terraform** con los módulos de `terraform-modules-iac`, nombres, tags y presupuesto correctos | Módulos de Terraform, MCP cliente de GitHub |
| **Guardrails en el PR** | Antes de fusionar: tags obligatorias, reglas CIS del catálogo, regiones y SKUs permitidos y costo estimado del cambio. Lo que cumple no necesita pedir permiso | Catálogo de reglas, ajustes de gobierno y costos |
| **Ambientes efímeros** | Un ambiente por rama con vencimiento, que se destruye solo | Golden path "ambiente", el job diario |
| **Acceso temporal (JIT)** | Pedir lectura a producción por horas o una cuota mayor, con aprobación y vencimiento automático | Perfiles, auditoría, *Mis pendientes* del aprobador |
| **Ayuda contextual** | El chat y el MCP en el IDE responden cómo pedir algo, con los runbooks y la guía, dentro de su alcance | Base de conocimiento, MCP |

**Fuera de alcance a propósito**: que la plataforma aplique cambios de infraestructura sin un PR revisado, y reemplazar el pipeline de despliegue de cada servicio (la plataforma lo enlaza y lo mide).

## Entregas, en orden

| # | Entrega | Aceptación |
|---|---|---|
| 8.1 | **Perfiles por área y alcance por equipo**, en el API, el panel, la IA y el MCP | Un desarrollador del equipo A no ve recursos, costos, hallazgos ni incidentes del equipo B por ninguna vía (panel, API, chat, MCP); prueba de regresión por cada vía |
| 8.2 | **Catálogo de servicios y scorecards** | Cada servicio con dueño y su ficha; el puntaje sube cuando se corrige lo que falta |
| 8.3 | **Golden paths por PR con guardrails** | Un desarrollador crea una base de datos desde el panel; el PR pasa los guardrails y se aplica sin intervención de plataforma salvo la revisión |
| 8.4 | **Acceso temporal y solicitudes con aprobación** | Un acceso pedido vence solo y queda en la auditoría con quien lo pidió y quien lo aprobó |
| 8.5 | **Avisos por área** | Cada área recibe sus avisos en su canal (hoy hay un solo webhook) |

## Decisiones (29-nov-2026)

| Tema | Decisión | Cómo se aplica |
|---|---|---|
| **Grupos de Entra ID** | Se crean, **uno por área y uno por equipo de desarrollo** | Con Terraform (`azuread_group`), como el resto de la identidad de la plataforma: un mapa `area → miembros` y otro `equipo → miembros`; cada grupo se asocia a su perfil y, los de equipo, a su alcance |
| **Dueño de los recursos** | Tag **`Owner`** con el correo de quien crea el recurso, **obligatoria**, igual que las demás tags obligatorias en todo lo que se crea | `Owner` entra en *Plataforma → Ajustes → Gobierno → Tags obligatorias* (lo que falta sale como incumplimiento y en la ficha del recurso). Los golden paths la ponen solos con el correo de quien pide. El **alcance de un equipo** son los recursos cuyo `Owner` pertenece al grupo del equipo (más las suscripciones, cuentas y namespaces que se le asignen), sin una tag extra. Bloquear en la nube lo que se cree sin tags (Azure Policy con `deny`, SCP en AWS) se propone en `platform-governance`, no se aplica desde aquí |
| **Módulos de los golden paths** | Los de **`terraform-modules-iac`** (GitHub de Miguel) | Cada golden path genera Terraform con esos módulos, en una versión fijada (`?ref=vX.Y.Z`), y lo propone como PR para revisión |

**PRs de los golden paths** (1-dic-2026): se abren en el **repositorio de cada proyecto**, que los revisa y aplica con su pipeline. Un repositorio público no recibe el correo de quien pide (la tag `Owner` usa el responsable del proyecto): la persona queda en la solicitud y en la auditoría.

## Avance

| Entrega | Estado |
|---|---|
| 8.1 Grupos de Entra ID por área y por equipo | Hecho |
| 8.1 Perfil y alcance en el API, el chat y el MCP ([`app/core/acceso.py`](../../backend/app/core/acceso.py)), apagado hasta definir `AUTHZ_AREAS` y `AUTHZ_TEAMS` | Hecho |
| 8.1 Panel por perfil (menú, acciones, resumen y reportes según el perfil) y Terraform del encendido (`profiles_enabled`) | Hecho |
| 8.1 Encendido en producción (1-dic) | Hecho |
| 8.1 "Ver como": un administrador mira el panel como un área o equipo, en solo lectura y auditado | Hecho |
| 8.1 Prueba con usuarios sintéticos | Hecho (14-dic): un usuario por área y por equipo contra el API real. Cada área entra solo a sus dominios y capacidades; nexpos y sspm ven solo lo suyo en recursos, hallazgos, incidentes y solicitudes, y tampoco lo cruzan por el chat ni por MCP (token con perfil de equipo); sin grupo, Entra ID no le da token (AADSTS50105) |
| 8.2 Catálogo de servicios y scorecards: *Activos → Servicios* ([detalle](../modules/inventory-governance.md#catálogo-de-servicios)) | Hecho (el alcance por equipo llega con la 8.1) |
| 8.3 Golden paths: base de datos y almacenamiento por PR, con guardrails ([detalle](../modules/golden-paths.md)) | Hecho: GitHub App `cloudops-golden-paths` conectada; probado de punta a punta el 14-dic-2026 en el repositorio de prueba (stack `web-api` pedido, aplicado, verificado *activo*, dado de baja y *retirado*) |
| 8.3 Más caminos: bóveda de secretos y servicio (Container App), y guardrails como check del PR (`cloudops/guardrails`) | Hecho |
| 8.3 Cola (complemento con Storage Queue y rol de datos) y ambiente efímero (stack en dev o lab, tier S, que vence en hasta 14 días y recibe su baja sola) | Hecho |
| 8.4 Acceso temporal: un área o equipo por horas, con aprobación de otro administrador y vencimiento solo ([detalle](../security.md#acceso-por-área-y-por-equipo)) | Hecho |
| 8.4 Cuota mayor de IA por horas y revisión trimestral de accesos (miembros desde Entra ID con `access_review_enabled`) | Hecho; permiso de Graph activo (la revisión lee los miembros desde Entra ID) |
| 8.5 Avisos por área: un canal por área con lo de sus dominios, además del general ([detalle](../modules/notifications-reports.md#motor-de-avisos)) | Hecho (14-dic): canales de soporte, seguridad, cumplimiento, finops y plataforma cargados en la bóveda de secretos y probados; dirección usa el general |
