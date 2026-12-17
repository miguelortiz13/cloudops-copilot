# Pendientes e integraciones futuras

> Registro de lo que falta. Las fases, sus criterios de salida y lo ya hecho están en la **[hoja de ruta](plan/07-hoja-de-ruta.md)**; el análisis completo, en el [plan de evolución](plan/README.md).

Estado al 14 de diciembre de 2026: las fases 0 a 3 están cerradas salvo el correo y el PR de remediación; los planes 10 a 14 (dominios, plataforma de IA, cierre del ciclo, acceso por área y self-service, solicitudes de infraestructura) están hechos y probados de punta a punta; el plan 15 (adaptación a una empresa solo Azure) tiene A0–A7 hechas y la variante privada aceptada en un qa efímero. Lo que falta depende sobre todo del tenant corporativo.

```mermaid
flowchart LR
    F0[Fases 0-1<br/><b>Cerradas</b>] --> F2[Fase 2 · AWS<br/><b>Implementada</b><br/>piezas que esperan recursos]
    F2 --> F3[Fase 3 · Valor<br/><b>Hecha</b><br/>falta correo y PR de remediación]
    F3 --> P10[Planes 10-14<br/><b>Hechos</b><br/>dominios, IA, áreas,<br/>golden paths y stacks]
    P10 --> P15[Plan 15 · Empresa Azure<br/><b>A0-A7 hechas</b><br/>tenant y piloto pendientes]
    classDef hecho fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef parcial fill:#fef3c7,stroke:#d97706,color:#78350f
    class F0,F3,P10 hecho
    class F2,P15 parcial
```

## Criterios que se cumplen con el tiempo

Solo hay que verificarlos en la fecha.

| Fecha | Qué verificar | Fase | Estado |
|---|---|---|---|
| 29-oct-2026 | El job diario lleva 14 días seguidos con éxito | 1 | ✅ Cumplido |
| 4-nov-2026 | Llegó el primer reporte mensual (octubre) con el PDF adjunto | 3 | ✅ Enviado el 4-nov a las 06:15 UTC (el paso de costos falló una vez por Cost Management y el reintento salió bien) |
| 5-nov-2026 | La factura de AWS de octubre coincide con el panel | 2 | ⏳ Pendiente: necesita una sesión SSO de AWS para leer la factura |
| 7-nov-2026 | El panel muestra 30 días de historia propia de inventario, costos y hallazgos | 1 | ✅ Costos con 30 días (9-oct al 7-nov); inventario y hallazgos sin revisar aparte |

## Bloqueados

No avanzan hasta que exista un recurso o se tome una decisión fuera del código.

| Pendiente | Qué lo desbloquea |
|---|---|
| StackSet de cuentas miembro de AWS | Una cuenta miembro en la organización de AWS (hoy solo existe la de gestión). La organización y sus SCP se gobiernan fuera de este proyecto |
| Leer estados de Terraform guardados en S3 | Un bucket de estados de Terraform en AWS |
| Probar el agente en EKS | Un clúster EKS (el agente es el mismo para cualquier clúster) |

## Lo que falta

| Tarea | Qué entrega | Estado |
|---|---|---|
| Tenant corporativo (plan 15, A7 real) | La variante privada desplegada en el tenant de la empresa | **Pendiente**: primero el informe de la [consulta al tenant](plan/15-consulta-tenant-corporativo.md) |
| Decisiones abiertas del plan 15 | Facturación, Kubernetes, red y volumen ([plan 15](plan/15-adaptacion-azure-empresarial.md#decisiones)) | Se responden con la consulta; repositorios: **GitHub** (decidido) |
| Piloto (plan 15, A8) | Un mes de uso con un producto, dos áreas y dos equipos | Se valida después del tenant |
| Proveedor de Azure DevOps (plan 15, A6) | PRs y checks en Azure DevOps | Construido; **en pausa** por decisión (los repos están en GitHub) |
| Avisos por correo | Un canal más del motor de avisos | Sin empezar (el enrutamiento por área está hecho) |
| Scorecards de Kubernetes en los clústeres | Aplicar el agente 1.5.0 (`kubectl apply -k k8s-agent/`) para que las reglas de probes, credenciales, PDB y autoescalado tengan dato | Código hecho (15-dic); falta aplicarlo en cada clúster |
| Estacionalidad mensual del pronóstico | Hoy semanal | Sin empezar |
| Diagnóstico de incidentes: lo que resta de la etapa B | Métricas, salud del recurso y despliegues de la nube como herramientas; cola y job si el diagnóstico en el API se pierde | En parte (chequeos HTTP y Azure Monitor ya son fuentes) |
| Bot de Teams con credencial federada | Volver a aprovisionar el bot sin secreto de cliente | Sin empezar |
| Inventario de clústeres EKS | Probar el agente en EKS | Espera un clúster EKS |

## Próximo trabajo (propuesto el 16-dic-2026)

### Optimización de los agentes de IA

Medido en Log Analytics (30 días): el chat tarda de 8 a 20 s, hace de 5 a 8 llamadas a herramientas por pregunta (`buscar_recursos` repetida hasta 4 veces) y usa de 13k a 26k tokens de entrada para respuestas de unos 180. Los evals están en 100 % pero no miden eficiencia, y la corrida del 7-dic falló sin cambios de código.

| Tarea | Qué entrega | Estado |
|---|---|---|
| Herramientas en paralelo y sin repetir | Las llamadas de un mismo paso corren en paralelo; un resultado idéntico se reutiliza dentro de la pregunta | Sin empezar |
| Herramientas mejores | `resumen` con conteos por nube, tipo, dueño y servicio; filtros por tag, proyecto y servicio en `buscar_recursos`; resultados sin campos nulos | Sin empezar |
| Streaming en el chat | La respuesta llega a medida que se genera, con "consultando costos…" mientras trabaja | Sin empezar |
| Conversación con memoria corta | Los últimos turnos viajan con la pregunta: "¿y de esos, cuáles cuestan más?" funciona | Sin empezar |
| 👍/👎 en cada respuesta | Guardado con su traza; los 👎 alimentan casos nuevos de eval | Sin empezar |
| Evals de eficiencia | Latencia, llamadas y tokens por caso con umbrales; cada caso 3 veces; casos de seguimiento, ambigüedad y alcance por equipo | Sin empezar |

### Plataforma DevOps/cloud

| Tarea | Qué entrega | Estado |
|---|---|---|
| **Incidentes de servicio y continuidad (DR)** | [Plan 16](plan/16-incidentes-y-continuidad.md): incidentes de serverless, bases de datos y servicios críticos con impacto en el cliente; pruebas de restauración, bitácora, evidencia inmutable y paquete para el auditor | En curso: 10.1 a 10.3 hechas (BIA, postura de respaldo, bóveda de evidencia); sigue 10.4 (planes DR y pruebas guiadas) |
| Métricas DORA | Frecuencia de despliegue, lead time, tasa de fallo de cambios y MTTR por equipo y servicio, desde despliegues, PRs e incidentes | Sin empezar |
| PR de remediación desde un hallazgo | El hallazgo abre un PR con el bloque `import` o la corrección en Terraform, con la GitHub App | Sin empezar |
| Autoservicio que dispara workflows | Desplegar, crear un servicio o pedir acceso desde un formulario con aprobación | Sin empezar |

## Hecho desde noviembre

| Fecha | Entrega |
|---|---|
| 14-dic-2026 | Pronóstico de costos con estacionalidad semanal; página de inicio de sesión con Entra ID y botón de cerrar sesión; variante privada aceptada en qa (módulos v0.6.1, `db-bootstrap.sh` con base privada); canales de avisos por área cargados; prueba de perfiles con usuarios sintéticos; stack real pedido, aplicado y dado de baja desde el panel |
| 14-dic-2026 | Key Vault para las credenciales; autorización por endpoint; recursos MCP y MCP cliente; stacks desde el panel (cola, adopción, ciclo de vida) |
| 12/13-dic-2026 | Plan 15 A0–A7 (código); la base se migra antes de desplegar el API; asistente de solicitudes con niveles y conexión |
| 1/2-dic-2026 | Plan 13: perfiles por área y equipo, "ver como", catálogo de servicios y scorecards, golden paths por PR con guardrails, acceso temporal, revisión trimestral de accesos, avisos por área. Plan 14: flujo de solicitudes con aprobación (9.1) |
| noviembre | Planes 10 a 12: dominios, ficha única, alertas de costo gestionables, ahorro realizado, excepciones de control, plataforma de IA (evals, trazas, guardas, MCP, base de conocimiento), SLO, tablero de valor, "Qué cambió" y "Mis pendientes", historia de incidencias de Kubernetes, drift de Terraform |

## Integraciones futuras

Cada integración mantiene la regla de solo lectura: la plataforma propone y una persona aplica.

| Integración | Para qué | Cómo encaja | Costo estimado |
|---|---|---|---|
| Google Cloud (GCP) | Tercer proveedor: inventario, costos (export de facturación a BigQuery), hallazgos | Un `GcpProvider` más en la [capa de proveedores](adr/0006-abstraccion-de-proveedores.md), federado con Workload Identity, sin llaves | Centavos |
| Correo | Avisos para quien no usa Discord, Slack o Teams | Un canal más en el motor de eventos | USD 0 con un plan gratuito |
| Jira, Azure Boards o GitHub Issues | Convertir hallazgos en tickets con dueño y vencimiento | Acción desde la bandeja de hallazgos; el ticket enlaza de vuelta | USD 0 |
| GitHub App | PRs de remediación con bloque `import` | **La App ya existe** (abre los PRs de las solicitudes); falta el PR por hallazgo | USD 0 |
| Defender for Cloud y Security Hub | Sumar sus hallazgos a la bandeja sin competir con ellos | **Hecho para Defender y Azure Policy** (`findings_external_sources`, plan 15 A4); falta Security Hub | Lo que cueste activarlos en cada nube |
| Azure Policy y SCP | Políticas como código: estado actual y generación de la política preventiva | Lectura del estado de cumplimiento; genera código para revisar | USD 0 |
| Segundo modelo de lenguaje | Alternativa a Gemini | **Hecho con Azure OpenAI** (`openai`, sin claves); Claude sería otra implementación de `app/llm` | Según uso |
| API pública | Que otros sistemas consulten la plataforma | **Hecho como servidor MCP** con tokens con perfil | USD 0 |

### Fase 4: candidatos

1. Costo unitario y reparto del gasto compartido.
2. Exposición por rutas (combinaciones de hallazgos).
3. Agente ligero dentro de clústeres privados.
4. Empaquetado como Helm chart para AKS.

Hechos de la lista original: drift de Terraform, alcance por equipo, ambientes separados (variante privada con `dev`/`qa`/`prod`) y acceso de otros sistemas por MCP con tokens con perfil.

**Fuera de alcance a propósito:** remediación automática, reemplazar un CSPM o un SIEM y orquestar despliegues de aplicaciones.

## Deuda técnica

- [ ] Las pruebas que mezclan fechas fijas con la fecha real se rompen solas con el paso del tiempo (pasó el 1-nov y el 7-nov): buscar las que quedan y fijarlas.
- [ ] Revisar por qué el panel cuenta 8 recursos de AWS en Terraform cuando los estados tienen 9 ARNs.
- [ ] Revisar por qué solo 3 de 9 creaciones de CloudTrail se asocian a un recurso.
- [x] Crear `docs/runbooks/` con los runbooks del [plan](plan/06-seguridad-calidad-operacion.md#runbooks) (9 runbooks en `backend/conocimiento/runbooks`).
- [x] Key Vault desplegado: las credenciales van por referencia (14-dic-2026). Logs en Log Analytics con tope diario.
- [ ] Convertir moneda en presupuestos y reporte (hoy se suma todo como USD; marcado `shortcut` en el código).
- [ ] Retirar los `from x import *` de los routers.
- [ ] Propagar `forceRefresh` en el camino KQL de `/api/inventory/resources` (hoy se ignora; marcado con `TODO`).
- [ ] Retirar endpoints heredados (`/api/stats`, `/api/resources`, `/api/subscriptions`, `/api/recommendations*`) cuando el panel deje de usarlos.
- [ ] Logging estructurado (JSON) en lugar de `print`, con correlación por petición.
- [ ] Cobertura de pruebas medida en la CI.
- [ ] Hacer configurables las claves de custodio y de evidencia IaC (`governance.py`) igual que las tags obligatorias.
- [ ] Respuestas en streaming en el chat.
- [ ] Generar `frontend/src/lib/types.ts` desde el OpenAPI.
- [ ] Revisión de accesibilidad con lector de pantalla y navegación completa por teclado.
- [ ] Borrar las ramas `feat/*` ya mergeadas en GitHub.
