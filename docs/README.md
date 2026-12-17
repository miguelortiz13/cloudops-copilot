# Documentación de CloudOps Copilot

> **[Plan de evolución](plan/README.md)**: diagnóstico, arquitectura objetivo, multinube, mejoras por módulo, infraestructura y hoja de ruta por fases. Lo que falta está en **[pendientes e integraciones futuras](roadmap.md)**.

## Producto

| Documento | Para qué |
|---|---|
| [Visión y propósito](vision.md) | Qué problema resuelve, para quién y qué no pretende hacer |
| [Requerimientos](requirements.md) | Requerimientos funcionales y no funcionales, con su estado |

## Diseño del sistema

| Documento | Para qué |
|---|---|
| [Arquitectura](architecture.md) | Componentes, capas del backend, servicios y la variante privada |
| [Flujos](flows.md) | Job diario, avisos, reporte mensual, inicio de sesión, solicitud de infraestructura y despliegue, con diagramas |
| [Modelo de datos](data-model.md) | Tablas del modelo canónico y lecturas sin abrir la base |
| [Decisiones de arquitectura (ADR)](adr/README.md) | Por qué el sistema es como es |

## Para empezar

| Documento | Para qué |
|---|---|
| [Primeros pasos](getting-started.md) | Levantar la plataforma en local, con o sin Docker |
| [Configuración](configuration.md) | Referencia de todas las variables de entorno |
| [Guía de desarrollo](development.md) | Estructura, pruebas, estilo y CI |

## Operación

| Documento | Para qué |
|---|---|
| [Despliegue en Azure](deployment.md) | Permisos, estado de Terraform, Key Vault, despliegue privado y destrucción |
| [Entornos dev, qa y prod](../infra/terraform/environments/README.md) | Variante privada: un estado por entorno, pasos tras el primer apply y pruebas de humo |
| [Operación](operations.md) | Recursos desplegados, costo, tareas del día a día y cambios de infraestructura |
| [Seguridad](security.md) | Modelo de amenazas, inicio de sesión, roles, perfiles por área y equipo, secretos y controles |
| [Runbooks](runbooks/README.md) | Qué hacer ante cada tipo de incidente (también los usa la IA) |
| [API](api.md) | Catálogo de endpoints |

## Módulos

- [Inventario y gobernanza](modules/inventory-governance.md)
- [Pedir infraestructura: golden paths y stacks](modules/golden-paths.md)
- [FinOps](modules/finops.md)
- [SecOps](modules/secops.md)
- [Cumplimiento](modules/compliance.md)
- [IaC y Terraform](modules/iac.md)
- [Avisos y reportes](modules/notifications-reports.md)
- [Agentes de IA](modules/ai-agents.md)
- [Incidentes (diagnóstico con IA)](modules/incidents.md)
- [Continuidad y recuperación ante desastres](modules/continuity.md)
- [Kubernetes](modules/kubernetes-sre.md)
- [Pipeline de inventario](modules/inventory-pipeline.md)

## Gobernanza de referencia

- [Política de tags](governance/tagging-policy.md)
- [Convención de nombres](governance/naming-convention.md)

## Integraciones

- [Microsoft Teams](integrations/teams.md)
- Discord y Slack: ver [avisos y reportes](modules/notifications-reports.md#destino-según-el-webhook)

## Seguimiento

- [Hoja de ruta por fases](plan/07-hoja-de-ruta.md)
- [Adaptación empresarial (plan 15)](plan/15-adaptacion-azure-empresarial.md) y la [consulta al tenant corporativo](plan/15-consulta-tenant-corporativo.md)
- [Incidentes de servicio y continuidad (plan 16, propuesto)](plan/16-incidentes-y-continuidad.md)
- [Pendientes e integraciones futuras](roadmap.md)
- [Changelog](../CHANGELOG.md)
