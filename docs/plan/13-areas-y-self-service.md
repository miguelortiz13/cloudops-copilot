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

## Decisiones abiertas

- **Grupos de Entra ID** por área: ¿existen o se crean? Se necesita uno por perfil (y por equipo de desarrollo, o un atributo de equipo).
- **Tag de equipo**: cuál identifica al dueño de un recurso (`Project`, `Team` u `Owner`). Debe ser obligatoria en *Plataforma → Ajustes → Gobierno* para que el alcance funcione.
- **Repositorio de infraestructura** donde los golden paths abren sus PRs, y quién los revisa.

## Avance

| Entrega | Estado |
|---|---|
| 8.1 Perfiles por área y alcance por equipo | Pendiente (decisiones abiertas) |
| 8.2 Catálogo de servicios y scorecards | Pendiente |
| 8.3 Golden paths por PR con guardrails | Pendiente |
| 8.4 Acceso temporal y solicitudes | Pendiente |
| 8.5 Avisos por área | Pendiente |
