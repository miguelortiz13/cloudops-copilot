# 16. Fase 10 · Incidentes de servicio y continuidad (recuperación ante desastres)

> Estado: **propuesto** (16-dic-2026). Nada implementado todavía; las preguntas de la sección *Decisiones* se responden antes de empezar la 10.1.

Un módulo único para lo que afecta al cliente y para demostrar que la empresa puede recuperarse:

1. **Incidentes de servicio**: no solo Kubernetes. Serverless de Azure (Functions, Container Apps, App Service), bases de datos, colas, almacenamiento y los servicios críticos del catálogo, con su impacto en el cliente.
2. **Recuperación ante desastres (DR)**: postura de respaldo de cada recurso crítico, planes con RTO y RPO, **pruebas de restauración** programadas y ejecutadas (guiadas o automáticas), con bitácora de seguimiento.
3. **Evidencia y cumplimiento**: cada prueba, restauración y decisión deja evidencia inmutable y auditada, mapeada a controles (ISO 27001, ISO 22301, SOC 2), con un paquete listo para el auditor.

## Qué hay hoy y qué falta

| Pieza | Hoy | Falta |
|---|---|---|
| Fuentes de incidentes | Alertmanager, Azure Monitor (Common Alert Schema), chequeos HTTP | Service Health y Resource Health de Azure, pruebas de disponibilidad de Application Insights, alertas base por tipo de recurso |
| Modelo del incidente | Centrado en el clúster (`cluster`), severidad, responsable, silencios, post-mortem, SLO por URL | Recurso y **servicio** afectados, **impacto en el cliente**, nivel del servicio, tiempos de atención (SLA), comunicación |
| Diagnóstico con IA | Herramientas de Kubernetes, inventario, hallazgos, cambios de Kubernetes | Métricas de Azure Monitor, salud del recurso, cambios de la nube (Activity Log), fallas de Application Insights |
| Catálogo de servicios | Servicio → recursos, dueño, runbook, scorecard | **Nivel de criticidad**, dependencias, RTO/RPO objetivo |
| Respaldo y DR | Nada | Inventario de respaldo, planes, pruebas, bitácora, evidencia, reglas |
| Cumplimiento | CIS e ISO 27001 sobre reglas de configuración, excepciones con vencimiento | Controles de continuidad (A.5.29, A.5.30, A.8.13, A.8.14), ISO 22301, evidencia de pruebas |

## Principios

- **La plataforma sigue siendo de solo lectura.** Lee la postura de respaldo con `Reader` + `Backup Reader`. Las restauraciones de prueba las ejecuta un **workflow con su propia identidad**, acotada a un grupo de recursos de pruebas, como hacen hoy los golden paths: la plataforma propone, una persona aprueba y el workflow actúa.
- **Nada se restaura sobre producción.** Una prueba restaura en un grupo de recursos aislado y efímero, valida y borra. Una restauración real, ante un incidente, se registra en la plataforma pero se ejecuta con el procedimiento de la empresa.
- **La evidencia no se puede editar.** Se guarda en un contenedor con política de inmutabilidad (WORM) y con su hash en la base; corregir algo es agregar una nota, nunca reemplazar.
- **Un nivel por servicio decide todo**: severidad de sus incidentes, frecuencia de pruebas, RTO/RPO exigidos y qué reglas le aplican.

## Niveles de criticidad (propuesta)

| Nivel | Ejemplo | Severidad mínima de su incidente | RTO / RPO objetivo | Prueba de restauración | Exigencias |
|---|---|---|---|---|---|
| **N1 · Crítico** | Afecta a clientes o ingresos directamente | Crítica | ≤ 1 h / ≤ 15 min | Trimestral, automática | Respaldo, réplica geográfica, alertas base, runbook, plan DR aprobado |
| **N2 · Alto** | Interno, afecta operación | Alta | ≤ 4 h / ≤ 1 h | Semestral | Respaldo, alertas base, runbook, plan DR |
| **N3 · Medio** | Apoyo, reconstruible | Media | ≤ 24 h / ≤ 24 h | Anual o guiada | Respaldo o reconstrucción documentada |

Los valores son configurables en *Plataforma → Ajustes*; la tabla es el valor inicial.

## Parte A · Incidentes de servicio

### A1. Incidente por servicio y recurso

- El incidente gana `resource_uid`, `service` (del catálogo) e **impacto**: *sin impacto*, *degradado* o *caído para clientes*, más los clientes o regiones afectados (texto libre, sin datos personales).
- La **severidad** sube sola al mínimo del nivel del servicio afectado: una alerta media sobre un recurso de un servicio N1 abre un incidente crítico.
- **Radio de impacto**: desde las dependencias del catálogo, una base de datos caída marca los servicios que la usan, y el incidente los lista.
- **Tiempos de atención (SLA)** por severidad: hasta el reconocimiento (*asumido*) y hasta la resolución, con aviso al responsable y escalamiento al área cuando se vencen.
- **Comunicación**: bitácora de lo comunicado (a quién, cuándo, por qué canal) y plantillas para clientes internos. Una página de estado pública queda fuera de alcance.

### A2. Fuentes nuevas

| Fuente | Qué trae | Cómo entra |
|---|---|---|
| **Azure Service Health** | Caídas y mantenimientos de Azure en las regiones y servicios que usa la empresa | Alerta del Activity Log al mismo webhook (Common Alert Schema) |
| **Resource Health** | Un recurso concreto no disponible (SQL, Function App, App Service…) | Igual |
| **Application Insights** | Pruebas de disponibilidad, picos de excepciones o fallas | Alerta de Azure Monitor (ya soportada) |
| **Alertas base** | Reglas recomendadas por tipo de recurso: SQL (CPU, DTU o vCore, conexiones fallidas, almacenamiento), Functions y Container Apps (errores 5xx, reinicios, latencia), Service Bus (mensajes en dead-letter), Storage (disponibilidad) | **Golden path** que abre un PR con las reglas en el repo del proyecto; un servicio N1 o N2 sin ellas falla su scorecard |

### A3. Diagnóstico para PaaS

Herramientas nuevas de solo lectura para el agente de incidentes y el chat:

- `metricas_recurso`: serie de las últimas horas de las métricas clave del tipo de recurso (Azure Monitor Metrics).
- `salud_recurso`: Resource Health actual y reciente.
- `cambios_nube`: Activity Log del recurso y su grupo (despliegues, cambios de configuración, escalados) en las últimas 48 h.
- `fallas_aplicacion`: excepciones y solicitudes fallidas de Application Insights agrupadas por operación.

Con eso, el diagnóstico de una Function con errores cruza el cambio desplegado hace 20 minutos con el pico de excepciones, como hoy hace con un rollout de Kubernetes.

## Parte B · Recuperación ante desastres

### B1. Postura de respaldo (lectura, diaria)

Paso nuevo del job, `respaldo`, que lee por cada recurso de datos:

| Recurso | Qué se lee |
|---|---|
| Azure SQL | PITR (días), retención de largo plazo (LTR), geo-réplica o grupo de failover, redundancia del respaldo |
| Azure Backup (VMs, Files, discos, AKS, PostgreSQL, Blobs) | Elemento protegido, política, **último respaldo exitoso**, estado del último trabajo, bóveda con borrado suave e inmutabilidad |
| Storage | Redundancia (LRS, ZRS, GRS), borrado suave de blobs y contenedores, versiones, restauración a un punto en el tiempo |
| Key Vault | Borrado suave y protección de purga (ya hay regla de seguridad) |
| Cosmos DB | Política de respaldo (periódico o continuo) y regiones |
| App Service y Functions | Respaldos configurados o despliegue reconstruible desde IaC |

Sale una **matriz de respaldo** por servicio: qué está protegido, desde cuándo, con qué RPO real, y qué no.

**Reglas nuevas**, en la misma bandeja de hallazgos y con el mismo ciclo de vida:

- `dr.backup.not-configured`: recurso de datos de un servicio N1 o N2 sin respaldo.
- `dr.backup.stale`: último respaldo exitoso más viejo que el RPO del nivel.
- `dr.backup.retention-below-policy`: retención menor a la exigida.
- `dr.no-geo-redundancy`: un recurso de un servicio N1 sin réplica o redundancia geográfica.
- `dr.vault.not-immutable`: bóveda sin inmutabilidad ni borrado suave (protección contra ransomware).
- `dr.test.overdue`: servicio cuya prueba de restauración venció.
- `dr.test.failed`: la última prueba falló o superó su RTO o RPO, y tiene acciones abiertas.

### B2. Plan de recuperación por servicio

Cada servicio del catálogo tiene un **plan DR** versionado:
- nivel, RTO y RPO objetivo;
- estrategia (restaurar respaldo, failover a otra región, reconstruir desde IaC);
- dependencias y el orden de recuperación;
- runbook enlazado;
- responsables (dueño y suplente);
- contactos de escalamiento;
- fecha de la última revisión.

El plan se **aprueba** (dueño del servicio y área de cumplimiento) y vence a los 12 meses: un plan vencido es un pendiente.

### B3. Pruebas de restauración

**Calendario.** La frecuencia sale del nivel y cada prueba programada aparece en *Mis pendientes* del responsable, con aviso 7 días antes y al vencer.

Hay dos formas de ejecutar una prueba.

| Modo | Para qué | Cómo |
|---|---|---|
| **Guiada** | Lo que no se puede automatizar, o la primera vez | Checklist del runbook paso a paso; la persona marca cada paso, anota tiempos y adjunta evidencia |
| **Automática** | Bases de datos, storage y elementos de Azure Backup | 1. La plataforma prepara la prueba: el punto de restauración y el destino aislado `rg-drtest-<servicio>-<fecha>`. 2. Una persona la aprueba. 3. Un workflow con identidad propia restaura, valida y destruye. 4. Los tiempos y el resultado vuelven solos a la plataforma |

**Validación automática** según el recurso:
- SQL: conectar, contar filas de las tablas elegidas y comparar con la producción a la hora del punto restaurado;
- storage: comparar la cantidad y los hashes de una muestra de blobs;
- aplicación: responder su ruta de salud contra la base restaurada.

**Qué se mide**:
- **RTO alcanzado**: desde el inicio de la restauración hasta que la validación pasa.
- **RPO alcanzado**: la distancia entre el punto restaurado y el momento del desastre simulado.
- Ambos contra el objetivo del nivel.

**Bitácora de la prueba**:
- programada, en curso, aprobada, con observaciones o fallida;
- cada paso con su hora y quién lo hizo;
- las **acciones de seguimiento**, cada una con responsable y fecha, cerradas con evidencia;
- la firma de quien revisa.

Una prueba no se cierra con acciones abiertas, salvo que se acepten como excepción con vencimiento.

### B4. Restauraciones reales

Cuando un incidente termina en una restauración real, se registra desde el incidente: qué se restauró, desde qué punto, quién la autorizó, el RTO y RPO reales y la pérdida de datos si hubo. Queda en el mismo registro de cumplimiento que las pruebas.

## Parte C · Evidencia, auditoría y cumplimiento

- **Bóveda de evidencia.** Un contenedor de storage con **política de inmutabilidad** (retención configurable; por ejemplo, 7 años) recibe todo:
  - archivos adjuntos, salidas de validación y capturas;
  - el reporte de cada prueba;
  - los planes aprobados.

  Cada pieza guarda en la base su hash SHA-256, quién la subió y cuándo. La plataforma muestra si el hash sigue coincidiendo.
- **Auditoría.** Toda acción (programar, aprobar, ejecutar, cerrar, aceptar una excepción) queda en `audit_log`, como hoy.
- **Mapeo a controles**:

  | Control | Evidencia que lo respalda |
  |---|---|
  | ISO 27001 A.5.29 · seguridad durante la disrupción | Planes DR aprobados, incidentes con comunicación |
  | ISO 27001 A.5.30 · preparación de las TIC para la continuidad | Pruebas con RTO/RPO medidos, calendario al día |
  | ISO 27001 A.8.13 · respaldo de la información | Matriz de respaldo, reglas `dr.backup.*` |
  | ISO 27001 A.8.14 · redundancia | `dr.no-geo-redundancy`, réplicas |
  | ISO 22301 cláusula 8.5 (ejercicios y pruebas) | Pruebas y su bitácora (marco opcional) |
  | SOC 2 A1.2 / A1.3 (disponibilidad y recuperación) | Lo mismo, si la empresa lo exige |

- **Cumplimiento de los recursos ante políticas**: se suma a lo que ya existe (reglas propias, Azure Policy y Defender como hallazgos, excepciones). Las políticas de respaldo de la empresa (por ejemplo, "toda base N1 con LTR de 12 meses") se escriben como reglas con parámetros en *Ajustes*, no como código.
- **Paquete para el auditor.** Exporta un periodo (por ejemplo, el año) como un PDF índice más un ZIP con:
  - planes vigentes;
  - pruebas con su evidencia y hashes;
  - restauraciones reales;
  - estado de las reglas y excepciones aceptadas, con su justificación.

## Parte D · Panel, avisos e IA

- **Operación → Continuidad**:
  - tablero por servicio con nivel, respaldo (verde, ámbar o rojo), última prueba, próxima prueba y RTO/RPO real contra objetivo;
  - calendario de pruebas;
  - bitácora;
  - bóveda de evidencia.
- **Operación → Incidentes** gana filtros por servicio, nivel e impacto, y el radio de impacto en la ficha.
- **Avisos**:
  - al área de plataforma: prueba por vencer, vencida o fallida, y respaldo atrasado de un N1;
  - al área de cumplimiento: plan por vencer y paquete del trimestre listo.
- **Reporte trimestral de continuidad**, en PDF como el mensual: cobertura de respaldo, pruebas hechas contra programadas, RTO/RPO alcanzados y acciones abiertas.
- **IA**:
  - redacta el reporte de la prueba a partir de su bitácora;
  - revisa un plan DR contra el inventario (dependencias que faltan, recursos sin respaldo);
  - responde en el chat "¿qué servicios N1 no tienen prueba este trimestre?" con una herramienta `continuidad`.

## Entregas, en orden

| # | Entrega | Aceptación |
|---|---|---|
| 10.1 | **Nivel y dependencias en el catálogo**; incidente con servicio, recurso, impacto y severidad mínima por nivel | Una alerta media sobre la base de un servicio N1 abre un incidente crítico con el radio de impacto |
| 10.2 | **Fuentes**: Service Health y Resource Health; tiempos de atención con escalamiento | Una caída simulada de Resource Health abre, avisa y escala al vencer su SLA |
| 10.3 | **Diagnóstico PaaS**: `metricas_recurso`, `salud_recurso`, `cambios_nube`, `fallas_aplicacion`; casos en la suite de evals | El diagnóstico de una Function con errores cita el despliegue que los causó |
| 10.4 | **Alertas base** por golden path y control en el scorecard | Un servicio N1 sin alertas base falla su scorecard; el PR las agrega |
| 10.5 | **Postura de respaldo** (paso `respaldo`) y reglas `dr.*` | La matriz muestra el último respaldo real de cada base; una sin respaldo abre su hallazgo |
| 10.6 | **Planes DR** con aprobación y vencimiento, y **pruebas guiadas** con bitácora y acciones | Una prueba guiada se programa, se ejecuta con evidencia y no cierra con acciones abiertas |
| 10.7 | **Bóveda de evidencia** inmutable con hashes y **paquete para el auditor** | El paquete de un trimestre se descarga y cada hash coincide |
| 10.8 | **Pruebas automáticas** de SQL y storage por workflow, con RTO/RPO medidos | Una prueba trimestral restaura una base en un grupo aislado, valida, mide y borra todo |
| 10.9 | **Continuidad en el panel**, reporte trimestral, avisos e IA | El reporte del trimestre sale solo y el chat responde qué pruebas vencen |

10.1 a 10.4 mejoran incidentes y se pueden usar solas; 10.5 a 10.9 construyen DR. Cada entrega lleva pruebas y documentación como las fases anteriores.

## Costo

- **Lectura** (postura, fuentes, diagnóstico): USD 0, son APIs de lectura.
- **Bóveda de evidencia**: centavos (GB en storage con inmutabilidad).
- **Pruebas automáticas**: lo que cueste el recurso restaurado mientras vive (una SQL serverless de prueba, minutos u horas) más el almacenamiento temporal. Con borrado automático y un tope por prueba en *Ajustes*, se estiman de USD 0,10 a 2 por prueba.
- Las alertas base las paga el proyecto dueño: unos centavos por regla al mes.

## Decisiones (pendientes)

1. **Niveles y valores**: ¿se adopta la tabla N1-N3 con esos RTO/RPO, o la empresa ya tiene su clasificación (BIA)?
2. **Dónde se restaura**: ¿una suscripción de pruebas aparte o un grupo de recursos en la de producción? Recomendado: una suscripción aparte, sin conectividad a producción.
3. **Identidad de las pruebas**: permisos de *Backup Operator* sobre las bóvedas y de *Contributor* solo en el destino de pruebas. ¿Quién los aprueba en la empresa?
4. **Marcos**: ¿ISO 27001 basta, o hace falta ISO 22301, SOC 2 o una regulación local (por ejemplo, del sector financiero)?
5. **Retención de evidencia**: ¿cuántos años, y si el auditor necesita acceso directo de solo lectura?
6. **Comunicación a clientes**: ¿se queda en la bitácora interna, o se integra luego con la herramienta de comunicación de la empresa?

## Fuera de alcance

- Orquestar el failover real de producción: la plataforma lo registra y mide, pero no lo ejecuta.
- Página de estado pública.
- Gestión de turnos de guardia completa (rotaciones, llamadas telefónicas); se integra con la herramienta que tenga la empresa.
- Respaldo de aplicaciones fuera de Azure en esta fase; AWS (AWS Backup) usaría el mismo modelo después.
