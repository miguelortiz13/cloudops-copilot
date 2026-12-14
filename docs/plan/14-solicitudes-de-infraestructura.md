# 14. Fase 9 · Solicitudes de infraestructura: stacks, cambios y aprobación

La fase 8.3 dejó *golden paths* de recursos sueltos (una base, una bóveda) que se proponen como PR. Esta fase los convierte en un **portal de infraestructura para desarrolladores**: pedir un **stack completo** o un **cambio sobre el stack del proyecto**, con un flujo de aprobación trazable de punta a punta. La conexión entre recursos (identidad, secretos, logs, alertas, presupuesto) la resuelve plataforma, no quien pide.

## Decisiones (2-dic-2026)

| Tema | Decisión |
|---|---|
| Forma de pedir | **Catálogo de stacks con tiers**: plantilla + entorno + tier + componentes opcionales. Ni recursos sueltos sin contexto ni HCL libre |
| Código | Un **módulo compuesto por stack** en `terraform-modules-iac` (`modules/azure/stacks/<stack>`), probado y versionado; el PR del proyecto es **una llamada a ese módulo** |
| Lo que se pide | Un **manifiesto** (YAML/JSON) validado: es el contrato entre el desarrollador y plataforma. El formulario lo arma; también se puede enviar desde el chat o el MCP |
| Quién aprueba | **Solo el administrador** (quien ve todo con rol administrador), nunca quien pidió |
| Aprobación automática | **Sí para entorno `dev` en tier S** dentro del presupuesto del equipo; queda en la línea de tiempo como aprobada por la política |
| Costo estimado | **Tabla fija por tier** en *Ajustes* (USD/mes por componente y tier) |
| Dónde vive el código | En el **repositorio de cada proyecto**, como hoy: la plataforma abre el PR y no fusiona ni aplica |

## Tipos de solicitud

| Tipo | Cuándo | Qué genera |
|---|---|---|
| **Stack nuevo** | Un servicio que empieza | `infra/terraform/stack_<nombre>.tf` con la llamada al módulo del stack |
| **Cambio** | Otra app, otro job, otra base dentro de lo que el stack admite; subir o bajar tier; quitar un componente | Cambia los valores de esa llamada (el desarrollador ve el *diff* del manifiesto y el del costo) |
| **Complemento** | Algo del catálogo que el stack no trae (los golden paths de la 8.3: base, storage, bóveda, servicio, cola) | Un archivo que usa las salidas del stack: grupo de recursos, entorno, identidad, logs y tags |
| **Especial** | Algo fuera del catálogo | Texto libre con justificación y costo. El administrador lo **agrega al catálogo** o lo aprueba como **excepción con vencimiento** (el equipo escribe el Terraform y el check del PR lo marca *fuera de catálogo*) |
| **Adopción** | Un proyecto con infraestructura previa (p. ej. nexpos) | Registra repositorio y referencias (`module.rg`, `module.cae`, identidad) para pedirle complementos y cambios sin rehacer nada |
| **Baja** | Retirar un stack o un componente | PR que lo quita; el destroy lo hace el pipeline del proyecto |

## Catálogo inicial de stacks

| Stack | Componentes | Opcionales |
|---|---|---|
| `web-api` | Container App (1..n apps), identidad, Key Vault, logs (Log Analytics + alertas), presupuesto | SQL serverless, storage, job programado |
| `worker` | Container App Job (1..n), identidad, storage, Key Vault, logs, presupuesto | SQL, cola (cuando el módulo exista) |
| `web-completa` | Static Web App + `web-api` | Dominio propio |
| `ambiente-rama` (después) | Copia de un stack en tier S que vence sola | — |

**Tiers**: S, M y L por entorno, cada uno con SKU, réplicas, CPU/memoria, tamaño de base, retención de logs y costo de la tabla. Reglas de política en *Ajustes*: qué tiers permite cada entorno (p. ej. `dev` solo S) y cuáles exigen justificación (p. ej. L en `prod`).

## Flujo y estados

```
borrador → enviada → en revisión ──→ aprobada → PR abierto → checks OK → fusionado → verificado → activo
                         │   ↑                                                  
                         ↓   │ (reenviada)
                    cambios pedidos
           ↘ rechazada        ↘ cancelada (quien pide, antes del PR)
```

- **Enviada**: validaciones (catálogo, tiers permitidos, cuota y presupuesto del equipo, nombre). Si es `dev` + S y entra en el presupuesto, pasa directo a **aprobada** por política.
- **En revisión**: el administrador ve el manifiesto (y el *diff* si es un cambio), el costo mensual y su delta, los guardrails, el historial del equipo y los comentarios. **Aprueba**, **rechaza** o **pide cambios**, siempre con comentario.
- **PR abierto**: un archivo, ramas con el prefijo del proyecto, check `cloudops/guardrails` (8.3) sobre el archivo.
- **Verificado**: tras fusionar, el inventario encuentra los recursos con las tags `Stack` y `StackRequest`; si faltan después de 48 h, la solicitud queda *incompleta* y se avisa.
- **Activo**: el stack aparece en *Activos → Servicios* (8.2) con su dueño y puntaje. A los 30 días se compara el costo real con el estimado.

**Línea de tiempo**: cada transición y cada comentario es un evento (quién, cuándo, estado anterior y nuevo, texto). Es la conversación de la solicitud y va también a la auditoría.

**Avisos**: al administrador, en el canal de plataforma (8.5) y en *Mis pendientes*; al desarrollador, en *Mis pendientes* y en el canal de su equipo si existe. Una solicitud en revisión más de 2 días hábiles sube de urgencia.

## Guardrails

- **En la solicitud**: stack y versión del catálogo, tiers del entorno, región del proyecto, **cuota por equipo** (stacks y solicitudes en curso) y **presupuesto mensual por equipo** (suma de lo estimado de sus stacks activos + lo pedido).
- **En el PR**: el check de la 8.3, ampliado: el archivo llama al módulo del stack en la versión aprobada y con los valores del manifiesto aprobado.
- **En la nube**: cada stack crea su presupuesto con alertas; las tags permiten atribuir el costo real.

## Entregas, en orden

| # | Entrega | Aceptación |
|---|---|---|
| 9.1 | **Flujo de solicitudes**: modelo, estados, línea de tiempo con comentarios, aprobación solo del administrador, auto-aprobación de dev S, avisos y *Mis pendientes*. Los golden paths de la 8.3 pasan a ser complementos dentro de este flujo | Una solicitud se envía, se piden cambios, se reenvía, se aprueba con comentario y abre el PR; todo queda en la línea de tiempo y la auditoría |
| 9.2 | **Módulo `stacks/web-api`** en `terraform-modules-iac` con tiers, pruebas (`terraform test`) y versión | `terraform test` en verde; el ejemplo despliega en dev tier S por USD ~0 |
| 9.3 | **Stack nuevo y cambio** desde el panel: asistente, costo por tier, *diff* de manifiesto | Un desarrollador pide `web-api` en dev S y le llega el PR sin intervención; en prod M el administrador lo aprueba |
| 9.4 | **Adopción y complementos** sobre stacks y proyectos existentes | nexpos pide un complemento usando sus referencias |
| 9.5 | **Verificación y vida del stack**: inventario por tags, catálogo de servicios, costo real vs estimado, baja | Un stack aplicado pasa a *activo* solo; una baja lo retira con su PR |
| 9.6 | **Especiales y excepciones**, `worker` y `web-completa` | Una solicitud especial aprobada como excepción vence y aparece en el check |

## Avance

| Entrega | Estado |
|---|---|
| 9.1 Flujo de solicitudes: complementos y especiales, revisión del administrador con comentarios, cambios pedidos y reenvío, aprobación por política (admin y dev S), línea de tiempo, avisos y *Mis pendientes* | Hecho |
| 9.2 Módulos `stack-web-api` con tiers S/M/L y `terraform test` (terraform-modules-iac v0.5.0) | Hecho |
| 9.3 Stack nuevo y cambio desde el panel: formulario con manifiesto, costo por tier, vista previa con *diff* y delta de costo; el PR crea o reemplaza `stack_<nombre>.tf` | Hecho |
| 9.4 Adopción y complementos: un complemento se conecta a `stack:<nombre>` (su identidad y su grupo de recursos), a identidades del proyecto (`identities`) y al grupo adoptado (`resource_group`); presupuesto del proyecto (`budget_usd`) | Hecho |
| 9.5 Verificación y vida del stack: tag `StackRequest` en el inventario (*activo* o *incompleto* a las 48 h), registro en el catálogo de servicios, costo real a 30 días, cambio aplicado al fusionar, baja con PR que borra el archivo y retira el stack | Hecho |
| 9.6 Especiales como excepción con vencimiento (90 días o fecha del administrador), PR vinculado y check *fuera de catálogo* que queda en rojo al vencer; stacks `worker` y `web-completa` | Hecho |

## Fuera de alcance

Que la plataforma aplique infraestructura sin un PR revisado; HCL escrito por quien pide dentro de la solicitud; stacks de AWS (la estructura lo admite, se suman después).
