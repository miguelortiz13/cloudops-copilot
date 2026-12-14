# Visión y propósito

## El problema

Un equipo de plataforma en Azure y AWS suele tener la información que necesita repartida en cinco portales por nube: Resource Graph o Resource Explorer para saber qué existe, Cost Management o la factura de AWS para saber cuánto cuesta, Defender o revisiones manuales para saber qué está expuesto, los estados de Terraform para saber qué está codificado, y `kubectl` para saber qué le pasa al clúster. Cada fuente responde una pregunta aislada, y las preguntas útiles cruzan varias:

- *¿Cuál de las cuentas de almacenamiento públicas es la más cara?* (seguridad × costo)
- *¿Qué recursos se crearon a mano esta semana y quién los creó?* (inventario × historial de cambios)
- *¿Cuánto de lo que dice estar en Terraform lo está de verdad?* (tags × estados)

## Qué es CloudOps Copilot

Una capa de observación y recomendación sobre Azure y AWS que:

1. **Consolida** inventario, costo real, postura de seguridad, cobertura de IaC y salud de Kubernetes.
2. **Cruza** esas fuentes con reglas de dominio definidas una sola vez y compartidas por el panel, los reportes y el chat.
3. **Explica** en lenguaje natural, a través de agentes de IA que reciben el mismo contexto que muestra el panel.
4. **Avisa** en Discord, Slack o Teams de hallazgos críticos, recolectores caídos, anomalías de gasto y presupuestos, y envía un reporte ejecutivo cada mes.
5. **Propone** remediaciones como código (HCL de Terraform, comandos `az`) para que una persona las revise y aplique.
6. **Atiende** pedidos de infraestructura: golden paths y stacks que llegan como un PR con guardrails al repo de cada proyecto; el equipo revisa, fusiona y aplica.
7. **Reparte** la información por área y por equipo: cada uno ve, recibe y consulta lo suyo.

## Principios

| Principio | En la práctica |
|---|---|
| **Solo lectura** | La identidad de la plataforma tiene rol `Reader` en Azure y un rol de lectura en AWS, asumido por federación sin llaves. Nada se modifica en las nubes sin aprobación humana. Los clústeres de Kubernetes se leen con un agente de solo lectura dentro de cada uno (ver [security.md](security.md#agente-de-kubernetes)). |
| **Una definición por regla** | Qué es Shadow IT, un disco huérfano o un Key Vault expuesto vive en un solo módulo (`governance.py`, `kql.py`, `pricing.py`). Si el panel y el chat dan cifras distintas, es un bug. |
| **Procedencia explícita** | Cada cifra declara si es facturación real, parcial o estimada, y sobre cuántas suscripciones se calculó. Nada se rellena con ceros. |
| **Evidencia antes que heurística** | Un recurso en un estado de Terraform *está* gestionado; un tag solo dice que alguien lo etiquetó. La plataforma distingue ambas cosas. |
| **Configurable, no a medida** | El esquema de tags, el nombre de la organización y las cuentas de estado son configuración, no código. |

## Para quién

- Equipos de plataforma, DevOps y SRE que operan Azure multi-suscripción y AWS multicuenta.
- Responsables de FinOps que necesitan showback por tag sobre la factura real.
- Equipos de seguridad que quieren priorizar hallazgos por impacto.
- Áreas de soporte, cumplimiento y dirección, y equipos de producto que piden infraestructura sin esperar a plataforma.
- Hoy se adapta a **una empresa** con Azure como nube principal ([plan 15](plan/15-adaptacion-azure-empresarial.md)); su equipo seguirá haciendo cambios de su lado.

## Qué no es

- **No es un CSPM completo.** Las reglas de seguridad cubren los hallazgos más frecuentes; no reemplazan a Defender for Cloud.
- **No remedia automáticamente.** Genera código y comandos; aplicarlos es decisión del equipo.
- **No cubre todas las nubes (todavía).** Azure y AWS sí; GCP es el siguiente proveedor ([pendientes](roadmap.md#integraciones-futuras)).

## Origen

El proyecto nació como herramienta interna de un equipo de plataforma y se reescribió como proyecto independiente: se eliminó toda configuración y dato de la organización original, se parametrizó lo específico de cada tenant y se documentó para que cualquiera pueda desplegarlo sobre su propia suscripción.
