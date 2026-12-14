# Arquitectura

## Vista de componentes

La plataforma vive en un grupo de recursos de Azure y observa Azure y AWS sin permisos de escritura. El job diario es el centro: lee las dos nubes, guarda en Azure SQL y deja las vistas calculadas en el File Share, de donde el API las sirve sin despertar la base. El API también consulta Azure en vivo para lo que no está en la base (inventario en tiempo real, Kubernetes).

```mermaid
flowchart LR
    U[Usuarios<br/>Entra ID · perfil por área o equipo] --> SWA
    TEAMS[Microsoft Teams] --> BOT[Azure Bot Service<br/>opcional]
    MCPC[Clientes MCP<br/>Claude, IDE] -->|token con perfil| API
    GH[GitHub Actions<br/>OIDC · imagen en GHCR] -.despliega.-> RG

    subgraph RG[Grupo de recursos de la plataforma · infra/terraform]
      SWA[Static Web App<br/>panel React]
      subgraph CAE[Container Apps Environment]
        API[API FastAPI<br/>+ servidor MCP]
        JOB[Job diario<br/>18 pasos]
        INVJ[Job de inventario<br/>opcional, por hora]
        K8W[Job k8s-watch<br/>cada 10 min]
      end
      SQL[(Azure SQL<br/>oferta gratuita)]
      FS[(File Share<br/>vistas y cachés)]
      KV[(Key Vault<br/>secretos por referencia)]
    end

    SWA -->|REST + token| API
    BOT -->|JWT Bot Framework| API
    API --> FS
    API -. bajo demanda .-> SQL
    JOB --> SQL & FS
    KV -.-> API & JOB & K8W

    subgraph AZ[Azure observado · Reader]
      ARG[(Resource Graph)]
      CM[(Cost Management)]
      ACT[(Activity Log)]
      TFS[(Estados de Terraform)]
    end
    subgraph AWS[AWS observado · rol de lectura por OIDC]
      RE[(Resource Explorer)]
      ATH[(Export FOCUS en S3 + Athena)]
      CT[(CloudTrail)]
    end
    K8S[Clústeres con el agente<br/>de solo lectura] -->|foto| FS

    JOB --> ARG & CM & ACT & TFS
    JOB --> RE & ATH & CT
    API --> ARG & CM
    API --> LLM[Gemini o Azure OpenAI]
    API -->|GitHub App: PR + check| REPOS[Repos de los proyectos]
    JOB & K8W --> WH[Avisos: canal general<br/>y un canal por área]
```

| Componente | Tecnología | Responsabilidad |
|---|---|---|
| Panel | React 19, TypeScript, Vite, MSAL | Seis dominios (Inicio, Activos, Costos, Riesgo, Operación, Plataforma), página de inicio de sesión con Entra ID, cerrar sesión, "ver como" y chat |
| API | FastAPI, Python 3.13 | Endpoints REST por dominio, autenticación, roles y perfiles (`core/acceso.py`), vistas desde caché, consultas en vivo y servidor MCP (`/mcp`) |
| Job diario | Container Apps Job, misma imagen que el API | Recolectores, drift, base de conocimiento, verificación de stacks, vistas precalculadas, reportes y avisos ([flujo](flows.md#job-diario-de-recolección)) |
| Job k8s-watch | Container Apps Job cada 10 minutos | Incidencias de los clústeres (avisos e historia) y chequeos de URLs para los SLO |
| Secretos | Key Vault (RBAC) | Webhooks, claves del modelo y de la GitHub App: las apps los leen por referencia con su identidad, no quedan en Terraform ni en el entorno |
| Solicitudes | GitHub App | Golden paths y stacks: cada solicitud aprobada abre un PR en el repo del proyecto y publica el check `cloudops/guardrails` ([golden paths](modules/golden-paths.md)) |
| Base de datos | Azure SQL serverless, SQLAlchemy, Alembic | Modelo canónico multinube ([modelo de datos](data-model.md)) |
| Proveedores | Azure SDK y REST; boto3 con credenciales federadas | Una implementación por nube detrás del mismo contrato ([ADR 0006](adr/0006-abstraccion-de-proveedores.md)) |
| Agentes | Gemini o Azure OpenAI (`LLM_PROVIDER`) + motor de reglas | Chat con herramientas, base de conocimiento con vectores, diagnóstico de incidentes y cupo por usuario |
| Pipeline | Scripts Python + bash | Exportación semanal del inventario a un Excel maestro con snapshots |
| Infraestructura | Terraform (azurerm, azuread, aws) | Container Apps, Static Web App, Azure SQL, identidades, Entra ID, almacenamiento y el módulo `aws-onboarding` |

## Backend por capas

```
app/main.py            ← crea FastAPI, middlewares (auth, CORS) e incluye routers
app/core/config.py     ← única fuente de configuración (lee .env)
app/core/container.py  ← crea los servicios una vez y los comparte; precarga de costos
app/core/deps.py       ← servicios como dependencias tipadas de FastAPI (Depends)
app/routers/*          ← traducen HTTP ↔ servicios; sin lógica de dominio
app/providers/base.py  ← contrato por capacidad y modelo canónico (ADR 0006)
app/providers/azure/*  ← AzureClient (credenciales, Resource Graph) y AzureProvider (el contrato sobre Azure)
app/providers/aws/*    ← AwsProvider: Resource Explorer, Athena (FOCUS) y CloudTrail con credenciales federadas
app/core/acceso.py     ← perfiles por área y equipo: qué dominios y capacidades ve cada uno y el alcance de datos
app/core/avisos.py     ← motor de avisos: canal general y canales por área según el dominio del aviso
app/dominios/*         ← API y lógica por dominio: inicio, activos (catálogo, drift, solicitudes y stacks), costos, riesgo y plataforma (accesos, revisión, MCP)
app/ai/*               ← agente con herramientas, base de conocimiento, guardas, diagnóstico de incidentes y cliente MCP
app/collectors/*       ← pasos del job diario (inventario, costos, hallazgos, KPIs, stacks, reporte, avisos) y k8s-watch
app/db/*               ← modelo canónico (SQLAlchemy) y conexión a Azure SQL
app/readmodel/*        ← vistas del panel desde la base, precalculadas por el job
app/reports/*          ← reporte ejecutivo mensual en PDF
app/services/*         ← lógica de dominio
app/agents/*           ← agente conversacional y generador de IaC
app/llm/*              ← interfaz de modelos de lenguaje (Gemini con google-genai o Azure OpenAI con identidad administrada) y límite por usuario
app/schemas/*          ← contratos Pydantic
```

### Servicios y dependencias

```mermaid
flowchart LR
    AZ[AzureClient<br/>credenciales + Resource Graph] --> INV[InventoryService]
    AZ --> COST[CostService]
    AZ --> MET[MetricsService]
    AZ --> SEC[SecOpsService]
    AZ --> TF[TfStateService]
    AZ --> AG[AzureInventoryAgent<br/>chat]
    COST --> FIN[FinOpsService]
    MET --> FIN
    SEC --> RISK[RiskService]
    COST --> RISK
    TF --> INV
    GOV[governance.py] -.reglas.-> INV & AG
    KQL[kql.py] -.consultas.-> SEC & FIN & AG
    PRC[pricing.py] -.tarifas.-> FIN & AG
    HIST[HistoryService] --- INV
```

- **`AzureClient`** (`app/providers/azure/`) encapsula la autenticación (Service Principal o `DefaultAzureCredential`) y el cliente de Resource Graph con caché y paginación por `skip_token`. Es la única puerta a Azure: una sola instancia compartida por todos los servicios.
- **`AzureInventoryAgent`** solo arma contexto y responde el chat; consulta Azure a través del mismo cliente.
- **El agente recibe los mismos servicios que el panel** (`attach_services`): comparte su caché y, sobre todo, sus reglas. Ver [ADR 0002](adr/0002-una-definicion-por-regla.md).
- **Los servicios se crean de forma perezosa** en la primera petición (`container.get_services`), para que el arranque no dependa de que Azure responda.

### Módulos de reglas compartidas

| Módulo | Define |
|---|---|
| `services/governance.py` | Evidencia de IaC, custodio, recursos derivados, Shadow IT, expresiones KQL equivalentes |
| `services/kql.py` | Catálogo de consultas de dominio (huérfanos, exposición, etc.) |
| `services/pricing.py` | Tarifas de referencia para estimaciones cuando no hay facturación |
| `core/config.py` | Tags obligatorias, dimensiones de showback, nombre de la organización |

## Flujos principales

Los flujos del job diario, los avisos, el reporte mensual, el inicio de sesión y el despliegue están en [flujos](flows.md). Aquí, los de las vistas en vivo.

### Resumen de inventario

```mermaid
sequenceDiagram
    participant P as Panel
    participant R as /api/inventory/summary
    participant I as InventoryService
    participant G as Resource Graph
    participant H as HistoryService
    P->>R: POST {subscriptionIds}
    R->>I: get_summary()
    I->>G: KQL con summarize (agregado en Azure)
    G-->>I: KPIs y distribuciones
    I-->>R: resumen (caché 5 min)
    R->>H: record(punto del día)
    R-->>P: KPIs
```

Los KPIs se calculan **en Resource Graph**, no descargando el inventario: el tiempo de respuesta deja de crecer con el tamaño del tenant (~1,3 s tanto con 600 como con 10.000 recursos). La implementación en memoria se conserva como referencia y respaldo, y `tests/integration/test_inventory_kpis.py` verifica que ambos caminos producen los mismos números.

### Costos con precarga

```mermaid
sequenceDiagram
    participant W as Hilo cost-warm
    participant C as CostService
    participant CM as Cost Management
    participant D as DATA_DIR/cost_cache
    participant P as Panel
    W->>C: ¿caché vigente?
    alt vigente
      C-->>W: esperar hasta que venza
    else vencida
      loop una suscripción cada 9 s
        W->>CM: costo por ResourceId (30 días)
      end
      W->>CM: segunda pasada sobre las que dieron 429
      C->>D: escritura atómica
    end
    P->>C: /api/finops/report
    C-->>P: desde caché (sin esperar a la API)
```

Cost Management limita la tasa con dureza (`429`). La precarga va en segundo plano y pausada, y la caché se persiste en `DATA_DIR` para que un reinicio no gaste la cuota de nuevo. Ver [ADR 0003](adr/0003-cache-de-costos-persistente.md).

### Chat

1. El router identifica el agente (`inventory`, `finops`, `secops`).
2. El agente arma el contexto con consultas paralelas bajo un **presupuesto de tiempo único** (25 s); lo que no llega se declara en `consultas_incompletas`.
3. Las listas viajan **acotadas** (`{muestra, total, truncado}`) para que el modelo diga "hay 212, te muestro 15".
4. Si no hay modelo configurado o falla (`app/llm`), responde el **motor de reglas** con los mismos datos.

## Persistencia

La historia vive en Azure SQL (inventario, costos, hallazgos con su ciclo de vida, clasificación, KPIs, ejecuciones del job y auditoría). El File Share (`DATA_DIR`) guarda las vistas precalculadas, la caché de costos en vivo, el Excel del pipeline y la sesión de Teams. Detalle en [modelo de datos](data-model.md).

## Despliegue privado (plan 15)

Con `private_network = true` el mismo Terraform despliega la variante corporativa ([`privado.tf`](../infra/terraform/privado.tf), [entornos](../infra/terraform/environments/README.md)):

```mermaid
flowchart LR
    U[Usuarios] --> FD[Front Door Premium + WAF<br/>única entrada]
    FD -->|Private Link| CAE
    subgraph VNET[VNet de la plataforma]
      subgraph CAE[Entorno de Container Apps interno]
        PANEL[Panel nginx] 
        API[API]
        JOBS[Jobs]
      end
      PE[Endpoints privados]
    end
    API & JOBS --> PE
    PE --> SQL[(Azure SQL)] & ST[(Storage)] & AOAI[Azure OpenAI]
```

- `/api` y `/mcp` van al API; el resto, al panel en contenedor (el Static Web App no se crea).
- Base, storage y Azure OpenAI sin acceso público; `scripts/db-bootstrap.sh` enciende el de la base solo mientras corre.
- Aceptado el 14-dic-2026 con un qa efímero en el laboratorio (desplegado, probado y destruido); el tenant corporativo queda pendiente.

## Decisiones de diseño

Las decisiones relevantes están registradas como ADR en [docs/adr](adr/README.md).
