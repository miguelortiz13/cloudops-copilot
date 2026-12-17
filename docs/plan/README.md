# Plan de evolución de CloudOps Copilot

Este plan describe qué le falta a la plataforma para pasar de **un panel que observa una nube** a **un sistema de operación cloud que ayuda a decidir y a actuar sobre varias nubes**, con qué arquitectura, en qué orden y con qué costo.

Está escrito para leerse por partes. Cada documento se sostiene solo y enlaza con los demás.

| # | Documento | Responde |
|---|---|---|
| 1 | [Diagnóstico](01-diagnostico.md) | Qué hay hoy, qué funciona y qué limita el crecimiento |
| 2 | [Arquitectura objetivo](02-arquitectura-objetivo.md) | Cómo debe quedar el sistema: proveedores, modelo de datos, recolectores, almacenamiento, eventos |
| 3 | [Multinube: AWS primero](03-multicloud.md) | Cómo se conecta AWS sin secretos, qué servicio cubre cada módulo, qué cuesta y qué riesgos tiene; y cómo seguiría GCP |
| 4 | [Plan por módulo](04-modulos.md) | Para cada módulo: estado, brechas, mejoras con su valor y criterios de aceptación |
| 5 | [Infraestructura de la plataforma](05-infraestructura.md) | Despliegue continuo, ambientes, base de datos, trabajos programados, observabilidad y costo |
| 6 | [Seguridad, calidad y operación](06-seguridad-calidad-operacion.md) | Autorización por rol, auditoría, pruebas, SLO, respaldo |
| 7 | [Hoja de ruta](07-hoja-de-ruta.md) | Fases, entregables, esfuerzo, costo, riesgos y métricas de éxito |
| 8 | [Kubernetes](08-kubernetes.md) | Reconstrucción del módulo con un agente de solo lectura en el clúster, por partes |
| 9 | [Agentes de IA y diagnóstico de incidentes](09-agentes-ia.md) | Motor único con herramientas, flujo de alertas a diagnóstico y reporte en Discord o Teams, y otros usos de IA |
| 10 | [Reestructuración por dominios](10-reestructuracion-por-dominios.md) | Los 6 dominios, qué es un módulo completo, los servicios comunes, la IA en cada dominio y las 6 fases (noviembre de 2026) |
| 11 | [Plataforma de IA](11-plataforma-ia.md) | Evals continuos, trazas, guardas contra prompt injection, servidor MCP y RAG: la capa común debajo de los agentes |
| 12 | [Fase 7 · Cerrar el ciclo y medir el valor](12-cerrar-el-ciclo-y-medir.md) | Que cada incidente deje aprendizaje, el valor se mida con números y la operación tenga SLOs (noviembre de 2026) |
| 13 | [Fase 8 · Acceso por área y self-service](13-areas-y-self-service.md) | Perfiles por área con alcance por equipo (también en la IA y el MCP), catálogo de servicios y golden paths por PR para desarrolladores |
| 14 | [Fase 9 · Solicitudes de infraestructura](14-solicitudes-de-infraestructura.md) | Stacks completos con tiers, cambios y complementos sobre el stack del proyecto, flujo de aprobación con línea de tiempo y módulos compuestos en terraform-modules-iac |
| 15 | [Adaptación a un ecosistema empresarial solo Azure](15-adaptacion-azure-empresarial.md) | Qué aguanta y qué no con 3.000+ recursos, varias suscripciones y AKS; dependencias del tenant destino y etapas A0–A8 (se trabaja en `develop`); la [consulta al tenant corporativo](15-consulta-tenant-corporativo.md) responde las decisiones abiertas |
| 16 | [Fase 10 · Incidentes de servicio y continuidad](16-incidentes-y-continuidad.md) | Incidentes de serverless, bases de datos y servicios críticos con impacto en el cliente; recuperación ante desastres con pruebas de restauración, bitácora, evidencia inmutable y cumplimiento |

Decisiones propuestas, registradas como ADR: [0006 Abstracción de proveedores](../adr/0006-abstraccion-de-proveedores.md) · [0007 Almacén de datos y recolectores](../adr/0007-almacen-de-datos-y-recolectores.md) · [0008 FOCUS como modelo de costos](../adr/0008-focus-como-modelo-de-costos.md).

---

## Visión

> **Una sola vista operativa de toda la nube de una organización —Azure, AWS y después GCP— que responde cuánto cuesta, qué está expuesto, qué está gobernado y qué está codificado, y que convierte cada hallazgo en una acción revisable: un PR de Terraform, una alerta con dueño o un ticket con fecha.**

Hoy la plataforma cumple la primera mitad para una nube y en vivo. Le faltan tres cosas para tener valor real en una organización:

1. **Memoria.** Todo se calcula al momento y se olvida. Sin histórico no hay tendencias, ni deuda que se pague, ni evidencia para una auditoría.
2. **Ciclo de vida.** Un hallazgo se muestra, pero nadie lo asume, lo acepta como riesgo o lo cierra. Sin dueño y sin estado, el panel informa pero no cambia nada.
3. **Alcance.** Solo Azure. Casi ninguna organización mediana vive en una sola nube, y el valor de una vista unificada crece con cada proveedor.

## Principios que se mantienen

Los principios que ya rigen el código (ver [visión](../vision.md) y los ADR 0001-0005) se extienden a todo lo nuevo:

| Principio | Cómo se extiende |
|---|---|
| **Solo lectura** | En AWS, un rol IAM de solo lectura asumido por federación, sin llaves. La remediación sigue siendo código para revisar (PR), nunca una escritura directa |
| **Una definición por regla** | Las reglas pasan a un catálogo por capacidad (`exposición de almacenamiento`, `puerto de administración abierto`) con una implementación por proveedor, no a un servicio por nube |
| **Procedencia explícita** | Cada cifra declara proveedor, cuenta, fuente (factura, estimación, export), ventana y antigüedad |
| **Evidencia antes que heurística** | En AWS, CloudTrail para "quién creó qué" y los estados de Terraform en S3 para la cobertura real de IaC |
| **Costo mínimo** | Cada componente nuevo se justifica con su costo mensual. El objetivo es seguir por debajo de **USD 20/mes** en un tenant personal con dos nubes |

## Alcance, en una tabla

| Capacidad | Hoy (Azure) | Fase 2 (+AWS) | Fase 4 (+GCP) |
|---|---|---|---|
| Inventario y gobernanza de tags | En vivo (Resource Graph) | + Resource Explorer / Config | + Cloud Asset Inventory |
| Costos | Cost Management (30 días) | + CUR 2.0 en FOCUS, unificado | + Billing export a BigQuery |
| Seguridad | 7 reglas propias | + Security Hub CSPM + reglas propias | + Security Command Center |
| IaC | Estados en Azure Storage | + estados en S3 | + estados en GCS |
| Kubernetes | 1 clúster AKS | + EKS, varios clústeres | + GKE |
| Cumplimiento | ISO 27001 vía Excel | ISO 27001 + CIS sobre la base de datos | + mapeo a SOC 2 |
| Histórico y ciclo de vida | No | Sí (base de datos) | Sí |
| Alertas y acciones | Webhook manual | Alertas programadas, PR de remediación | Integraciones de tickets |
