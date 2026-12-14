# CloudOps Copilot

[![CI](https://github.com/miguelortiz13/cloudops-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/miguelortiz13/cloudops-copilot/actions/workflows/ci.yml)
[![CD](https://github.com/miguelortiz13/cloudops-copilot/actions/workflows/cd.yml/badge.svg)](https://github.com/miguelortiz13/cloudops-copilot/actions/workflows/cd.yml)
![Azure](https://img.shields.io/badge/Cloud-Azure-0089D6?logo=microsoftazure&logoColor=white)
![AWS](https://img.shields.io/badge/Cloud-AWS-232F3E?logo=amazonwebservices&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/UI-React%20%2B%20Vite-61DAFB?logo=react&logoColor=black)
![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?logo=terraform&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)

**Copiloto de operaciones cloud para Azure y AWS.** Reúne en un solo panel, y en un chat con agentes de IA, las preguntas que un equipo de plataforma se hace todos los días:

- **¿Qué tenemos?** Inventario de todas las suscripciones de Azure y cuentas de AWS en un solo modelo, con cumplimiento de tags, candidatos a Shadow IT y quién creó cada recurso.
- **¿Cuánto cuesta y dónde se desperdicia?** FinOps sobre la facturación real (Cost Management y el export FOCUS de AWS), con presupuestos y anomalías.
- **¿Qué está expuesto?** Hallazgos de seguridad ordenados por severidad y por el dinero que hay detrás.
- **¿Qué está codificado?** Cobertura real de Terraform leída de los estados, y generación de HCL para importar lo que falta.
- **¿Qué le pasa al clúster?** Salud e incidencias de cualquier clúster de Kubernetes (AKS, EKS u on-premise) con un agente de solo lectura.
- **¿Qué tengo que saber hoy?** "Mis pendientes", avisos en Discord, Slack o Teams (un canal general y uno por área) y un reporte ejecutivo mensual en PDF.
- **¿Qué pasó y cómo lo arreglamos?** Incidentes de Alertmanager y Azure Monitor con diagnóstico de IA, post-mortem, silencios y SLO.
- **¿Puedo pedir infraestructura sin esperar?** Golden paths y stacks completos desde el panel: vista previa con costo, aprobación según el cupo y un PR con guardrails en el repo del proyecto.

Cada persona ve lo de su **área** (soporte, seguridad, cumplimiento, finops, plataforma, dirección) o de su **equipo**, en el panel, en el chat y por MCP.

Todo con identidades de **solo lectura**: Reader en Azure y un rol de lectura en AWS asumido por federación, sin llaves guardadas: la plataforma observa y recomienda; los cambios los aprueba y aplica una persona. Se despliega en Azure por centavos al mes: Container Apps con escala a cero, un job diario, Azure SQL gratuita, Static Web App gratuita, Key Vault y Entra ID ([despliegue](docs/deployment.md)). Para una empresa hay una variante privada, con endpoints privados y Front Door con WAF como única entrada ([plan 15](docs/plan/15-adaptacion-azure-empresarial.md)).

---

## Capturas

| Resumen (modo oscuro) | Costos: visión general |
|---|---|
| ![Resumen](docs/assets/resumen-oscuro.png) | ![Costos](docs/assets/costos-claro.png) |
| **Seguridad** | **Optimización y ahorro** |
| ![Seguridad](docs/assets/seguridad-claro.png) | ![Ahorro](docs/assets/ahorro-claro.png) |

## Arquitectura en una imagen

```mermaid
flowchart LR
    U[Áreas y equipos<br/>Entra ID] --> W[Panel React<br/>Static Web App]
    T[Microsoft Teams] --> B[Azure Bot Service]
    M[Clientes MCP] -->|token con perfil| A
    W -->|REST + Entra ID| A[API FastAPI + MCP<br/>Container Apps]
    B -->|JWT Bot Framework| A

    subgraph Plataforma
      A --> FS[(File Share<br/>vistas precalculadas)]
      J[Job diario<br/>Container Apps Job] --> DB[(Azure SQL<br/>modelo canónico)]
      J --> FS
      A --> G[Agentes IA<br/>Gemini o Azure OpenAI<br/>+ motor de reglas]
      KV[(Key Vault)] -.secretos.-> A & J
    end
    A -->|GitHub App: PR + check| R[Repos de los proyectos]

    J -->|Reader| AZ[(Azure<br/>Resource Graph · Cost Management<br/>Activity Log · estados de Terraform)]
    J -->|OIDC, solo lectura| AWS[(AWS<br/>Resource Explorer · FOCUS + Athena<br/>CloudTrail)]
    A -->|en vivo| AZ
    J --> N[Avisos y reporte mensual<br/>canal general y por área]
```

Detalle completo en [docs/architecture.md](docs/architecture.md).

## Inicio rápido

```bash
git clone git@github.com:miguelortiz13/cloudops-copilot.git
cd cloudops-copilot
make setup                 # virtualenv + npm ci + backend/.env desde el ejemplo
# completar backend/.env con un Service Principal de solo lectura
make dev                   # API en :8000, panel en :5173
```

O con Docker: `docker compose up --build` (API en `:8000`, panel en `:8080`).

Sin credenciales de Azure la plataforma arranca igual y responde en modo degradado; sin modelo de lenguaje (`GEMINI_API_KEY` o Azure OpenAI) el chat usa el motor de reglas local. En local no hay inicio de sesión; con las variables de Entra ID el panel muestra su página de inicio de sesión. Guía completa en [docs/getting-started.md](docs/getting-started.md).

## Módulos

El panel se organiza en seis dominios: **Inicio** (resumen, mis pendientes, valor), **Activos**, **Costos**, **Riesgo**, **Operación** y **Plataforma** ([plan 10](docs/plan/10-reestructuracion-por-dominios.md)).

| Módulo | Qué resuelve | Documento |
|---|---|---|
| Inventario y gobernanza | KPIs agregados en Resource Graph, matriz de tags, Shadow IT con regla de cuatro señales, histórico diario | [inventory-governance.md](docs/modules/inventory-governance.md) |
| Costos (FinOps) | Primero la visión global: gasto de 30 días, tendencia diaria, proyección y desgloses por servicio, grupo, suscripción, región y tag. Después, ahorro: recursos sin uso, right-sizing, reservas, presupuestos y anomalías | [finops.md](docs/modules/finops.md) |
| SecOps | NSG, storage, Key Vault, SQL, HTTPS; exposición priorizada por severidad × gasto | [secops.md](docs/modules/secops.md) |
| Catálogo de servicios | Servicios con dueño, runbook y chequeo; scorecards; productos y microservicios por etiquetas | [plan 13](docs/plan/13-areas-y-self-service.md) |
| Pedir infraestructura | Golden paths (complementos) y stacks completos por PR con guardrails, aprobación por cupo, ciclo de vida y verificación | [golden-paths.md](docs/modules/golden-paths.md) |
| Cumplimiento | Estado de los controles de CIS Azure 2.0.0 e ISO 27001:2022 con su evidencia, catálogo de reglas y clasificación ISO de activos con corrección manual auditada | [compliance.md](docs/modules/compliance.md) |
| IaC | Cobertura real desde los estados de Terraform y generador de HCL con `import {}` | [iac.md](docs/modules/iac.md) |
| Agentes de IA | Chat con herramientas y citas, base de conocimiento, evals, trazas, guardas, servidor MCP y cupo por usuario | [ai-agents.md](docs/modules/ai-agents.md) |
| Incidentes | Alertmanager, Azure Monitor y chequeos HTTP; diagnóstico de IA, gestión, silencios, post-mortem y SLO | [incidents.md](docs/modules/incidents.md) |
| Kubernetes | Clústeres de AKS, EKS o fuera de la nube con un agente de solo lectura: flota con fin de soporte, salud, incidencias, logs, avisos, chat y hallazgos CIS | [kubernetes-sre.md](docs/modules/kubernetes-sre.md) |
| Avisos y reportes | Hallazgos críticos, recolectores caídos, anomalías de gasto y presupuestos en Discord, Slack o Teams, con un canal por área; resumen semanal y reporte ejecutivo mensual en PDF | [notifications-reports.md](docs/modules/notifications-reports.md) |
| Teams | Bot conversacional y reportes proactivos | [teams.md](docs/integrations/teams.md) |

## Estructura del repositorio

```
cloudops-copilot/
├── backend/                  API FastAPI y job diario (misma imagen)
│   ├── app/
│   │   ├── core/             configuración, contenedor de servicios, roles, perfiles (acceso.py), avisos y auditoría
│   │   ├── dominios/         API y lógica por dominio: inicio, activos (catálogo, solicitudes, stacks), costos, riesgo, plataforma
│   │   ├── ai/               agente con herramientas, base de conocimiento, guardas y cliente MCP
│   │   ├── llm/              Gemini o Azure OpenAI detrás de una interfaz, con cupo por usuario
│   │   ├── providers/        acceso a cada nube detrás de un contrato común (Azure y AWS)
│   │   ├── collectors/       pasos del job diario: inventario, costos, hallazgos, KPIs, reporte y avisos
│   │   ├── db/               modelo canónico (SQLAlchemy) sobre Azure SQL
│   │   ├── readmodel/        vistas del panel desde la base, precalculadas
│   │   ├── reports/          reporte ejecutivo mensual en PDF
│   │   ├── agents/           agente de chat y generador de IaC
│   │   ├── routers/          endpoints REST por módulo
│   │   ├── services/         lógica de dominio de las vistas en vivo
│   │   └── schemas/          modelos Pydantic
│   ├── migrations/           migraciones de Alembic
│   ├── pipelines/inventory/  pipeline semanal de inventario a Excel
│   └── tests/                unitarias, de contrato (respuestas grabadas) e integración
├── frontend/                 panel React + TypeScript + Vite, con Vitest y Playwright
├── infra/
│   ├── terraform/            infraestructura de la plataforma en Azure (y la variante privada, environments/)
│   └── modules/aws-onboarding/  federación, rol de lectura, Resource Explorer y export de costos en AWS
├── k8s-agent/                agente de solo lectura para clústeres de Kubernetes
├── integrations/teams-bot/   manifiesto de la app de Teams
├── scripts/                  dev, bootstrap del estado, deploy y destroy
└── docs/                     documentación
```

## Documentación

Empieza por el [índice de documentación](docs/README.md). Lo más consultado:

- [Requerimientos](docs/requirements.md), [arquitectura](docs/architecture.md), [flujos](docs/flows.md) y [modelo de datos](docs/data-model.md).
- [Operación](docs/operations.md): recursos, costo y tareas del día a día.
- [Configuración](docs/configuration.md): todas las variables de entorno.
- [Despliegue en Azure](docs/deployment.md): permisos, Terraform y publicación.
- [API](docs/api.md): catálogo de endpoints.
- [Seguridad](docs/security.md): modelo de amenazas y controles.
- [Plan de evolución](docs/plan/README.md): arquitectura objetivo, AWS y multinube, dominios, IA, áreas y self-service, solicitudes de infraestructura y adaptación empresarial.
- [Pendientes e integraciones futuras](docs/roadmap.md).

## Comandos útiles

```bash
make help            # lista de objetivos
make test            # pruebas unitarias, sin tocar Azure
./scripts/smoke-test.sh  # prueba de humo del API desplegado
make lint            # ruff + eslint
make tf-validate     # terraform validate sin backend remoto
make deploy          # infraestructura + backend + frontend en Azure
```

## Licencia

[MIT](LICENSE) © 2026 Miguel Ortiz
