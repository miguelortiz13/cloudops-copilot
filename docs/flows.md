# Flujos del sistema

Seis flujos mueven la plataforma. El principal es el job diario, que lee las dos nubes y deja todo listo para el panel; los avisos y el reporte mensual son sus últimos pasos. Los componentes que aparecen aquí están descritos en [arquitectura](architecture.md).

## Job diario de recolección

Un Container Apps Job corre una vez al día (`collector_cron`, por defecto 06:00 UTC) y ejecuta 18 pasos en orden ([`app/collectors/run.py`](../backend/app/collectors/run.py)). Cada paso usa su propia transacción y deja su resultado en `collector_runs`: si uno falla (por ejemplo, AWS), los demás siguen y el job termina marcado con error.

```mermaid
flowchart LR
    subgraph L[1 · Leer y guardar]
      INV[inventory<br/>inventory_aws<br/>inventory_kubernetes] --> DR[drift] --> CLS[classification<br/>ISO] --> CST[costs<br/>costs_aws] --> RSP[respaldo] --> FND[findings<br/>findings_aws<br/>findings_kubernetes] --> KPI[kpis]
    end
    subgraph P[2 · Preparar el panel]
      CC[costcache<br/>costos en vivo] --> RM[readmodel<br/>vistas por defecto]
    end
    subgraph C[3 · Comunicar y verificar]
      REP[report · weekly<br/>reportes] --> KN[knowledge<br/>base de conocimiento] --> STK[stacks<br/>verificación de solicitudes] --> NOT[notify<br/>avisos]
    end
    KPI --> CC
    RM --> REP
    L --> SQL[(Azure SQL)]
    RM --> FS[(File Share)]
    REP & NOT --> WH[Webhook general y<br/>un canal por área]
```

- Los pasos `*_aws` solo corren si la federación con AWS está configurada; los `*_kubernetes`, si hay clústeres con agente.
- `respaldo` lee de Resource Graph la protección de cada recurso de datos (Azure Backup, PITR de SQL, Cosmos DB, servidores flexibles, replicación de Storage) y la inmutabilidad de las bóvedas; `findings` abre con eso y el BIA de cada servicio las reglas `dr.*` ([Continuidad](modules/continuity.md)).
- `stacks` verifica las solicitudes fusionadas: las marca activas cuando sus recursos aparecen con el tag `StackRequest` (o incompletas a las 48 h), las suma al catálogo, registra el costo real a los 30 días, retira las dadas de baja, abre la baja de los stacks efímeros vencidos y avisa de las excepciones que vencen.
- Un paso termina `ok`, `parcial` (parte del alcance no respondió; lo leído vale) o `error`. Administración muestra el último estado de cada uno.
- Reejecutar a mano: `az containerapp job start` sobre el job, o solo algunos pasos con `python -m app.collectors.run --only costs,findings`.

## Avisos (paso `notify`)

Detalle de los eventos en [avisos y reportes](modules/notifications-reports.md).

```mermaid
flowchart TD
    A[Marca de agua: until del último aviso correcto<br/>la primera vez, últimas 26 h] --> B[Hallazgos altos o críticos detectados,<br/>reabiertos o vencidos desde la marca]
    A --> C[Recolectores con dos fallas seguidas]
    A --> U[Recursos nuevos fuera de Terraform<br/>creados por una persona]
    D[Costos: anomalías de los últimos 3 días<br/>y presupuestos del mes] --> E{¿Clave ya enviada?<br/>detail.sent}
    E -- sí --> X[Se descarta]
    E -- no --> F
    B & C & U --> F{¿Hay algo que avisar?}
    F -- no --> OK[ok, sin envío]
    F -- sí --> G[Mensaje según el host:<br/>embed en Discord, texto en Slack,<br/>tarjeta adaptable en Teams]
    G --> H{¿El webhook general respondió 2xx?}
    H -- sí --> I[ok: guarda until y las claves vigentes]
    I --> AR[Copia a los canales de las áreas<br/>a las que toca el dominio del aviso]
    H -- no --> J[error: el día siguiente reintenta lo mismo]
```

## Reporte mensual (paso `report`)

```mermaid
flowchart TD
    A{¿Día 4 o después?} -- no --> Z[ok, nada que hacer]
    A -- sí --> B{¿El mes anterior ya se envió?}
    B -- sí --> Z
    B -- no --> C{¿Hay datos de ese mes?}
    C -- no --> Z
    C -- sí --> D[Cifras del mes: gasto contra presupuesto,<br/>hallazgos, inventario, ejecuciones del job]
    D --> E{¿Discord?}
    E -- sí --> F[PDF adjunto]
    E -- no --> G[Resumen con enlace a Reportes]
    F & G --> H[Guarda el mes enviado]
```

Se espera al día 4 porque los costos llegan con hasta 72 h de retraso. Desde el panel se descarga el de cualquier mes (`GET /api/reports/monthly?month=AAAA-MM`).

## Inicio de sesión y autorización

```mermaid
sequenceDiagram
    participant U as Usuario
    participant P as Panel (MSAL)
    participant E as Entra ID
    participant A as API
    U->>P: abre el panel
    P-->>U: sin sesión: página de inicio de sesión
    U->>P: Iniciar sesión con Microsoft
    P->>E: token para api://…/access_as_user
    E-->>P: token con grupos (solo usuarios asignados)
    P->>A: petición con bearer token
    A->>A: valida firma, emisor, audiencia y expiración
    A->>A: rol = el mayor de sus grupos (lector, operador, administrador)
    A->>A: perfil = sus grupos de área y de equipo (acceso.py)
    A-->>P: respuesta, o 403 si el rol o el perfil no alcanzan
    A->>A: cada escritura queda en audit_log
    U->>P: Cerrar sesión (barra lateral)
    P->>E: logout
    E-->>P: vuelve a la página de inicio de sesión
```

Detalle en [seguridad](security.md#autenticación-del-api).

## Solicitud de infraestructura

```mermaid
flowchart LR
    U[Persona] -->|formulario o asistente| V[Vista previa:<br/>recursos, costo, guardrails]
    V --> S[Solicitud]
    S --> A{¿Dentro del cupo<br/>y del catálogo?}
    A -- sí --> AUTO[Aprobada sola]
    A -- no --> APR[Aprobador decide]
    AUTO & APR --> PR[PR en el repo del proyecto<br/>con el check cloudops/guardrails]
    PR --> M[Merge y apply<br/>por el equipo]
    M --> VER[Paso stacks:<br/>activo, en el catálogo, costo real]
```

Detalle en [golden paths](modules/golden-paths.md).

## Despliegue continuo

```mermaid
flowchart LR
    PR[Pull request] --> CI[CI: ruff · pytest · eslint · Vitest · build<br/>Playwright · Trivy · pip-audit · npm audit<br/>gitleaks · terraform validate]
    CI --> M{merge a main}
    M --> QC{Qué cambió}
    QC -->|backend| IMG[Imagen en GHCR<br/>firmada]
    QC -->|frontend| WB[Compilar el panel]
    IMG -->|con migraciones nuevas| MIG[Migrar la base<br/>job con la imagen nueva]
    IMG --> API[Nueva revisión del API<br/>y de los jobs]
    MIG --> API
    API --> SWA[Publicar el panel]
    WB --> SWA
    API --> SMOKE[Prueba de humo]
    SWA --> SMOKE
```

Solo se despliega lo que cambió: un cambio solo del panel no reconstruye la imagen, y uno sin migraciones nuevas no arranca el job de migración. Si cambian los dos lados, el panel se compila mientras se construye la imagen y se publica después del API.

GitHub Actions entra a Azure por OIDC, sin secretos guardados. La infraestructura se cambia aparte, con `terraform apply` manual ([operación](operations.md#cambios-de-infraestructura)).
