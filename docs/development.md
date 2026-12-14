# Guía de desarrollo

## Entorno

```bash
make setup     # backend/.venv + npm ci + backend/.env
make dev       # API con recarga en :8000, panel en :5173
```

## Convenciones

- **Idioma:** el dominio, los comentarios y la documentación están en español; los identificadores técnicos de frameworks se mantienen en inglés. En código nuevo, sigue el idioma del módulo que tocas.
- **Comentarios que explican el porqué.** El código existente documenta las decisiones con la medición que las motivó ("medido en un tenant real, esto señalaba el 90 %..."). Mantén ese estándar: un cambio de regla sin evidencia no se acepta.
- **Una definición por regla.** Si necesitas una regla de dominio, búscala en `governance.py`, `kql.py` o `pricing.py` antes de escribirla. Si no existe, créala ahí y consúmela desde el servicio y el agente.
- **Nada de valores de una organización en el código.** Todo lo que dependa del tenant va a `app/core/config.py` y al `.env`.
- **Procedencia de las cifras.** Si un número puede ser real o estimado, la respuesta debe decir cuál es.

## Estructura del backend

| Carpeta | Contiene | No contiene |
|---|---|---|
| `app/core` | Configuración, contenedor de servicios, roles y perfiles (`acceso.py`: toda ruta nueva se clasifica en `REGLAS`), avisos, auditoría | Lógica de dominio |
| `app/dominios/<dominio>` | API (`api.py`) y lógica de los dominios nuevos: inicio, activos, costos, riesgo, plataforma | Acceso directo a la nube (usa proveedores y servicios) |
| `app/routers` | Traducción HTTP ↔ servicios de los módulos anteriores a los dominios, validación de entrada | Consultas KQL, reglas |
| `app/ai` · `app/llm` | Agente con herramientas, conocimiento, guardas, MCP; interfaz del modelo (Gemini o Azure OpenAI) | SDKs fuera de `app/llm` |
| `app/services` | Reglas y acceso a Azure | Objetos de FastAPI |
| `app/agents` | Chat y generación de código | Reglas propias (las toma de `services`) |
| `app/schemas` | Contratos Pydantic | Lógica |

Los endpoints declaran los servicios que usan como parámetros tipados de [`app/core/deps.py`](../backend/app/core/deps.py):

```python
@router.get("/api/finops/costs")
def get_cost_overview(cost_overview: CostOverviewDep, subscriptions: Optional[str] = None): ...
```

En las pruebas se sustituye el contenedor completo con `app.dependency_overrides[deps.services]` (ver [`tests/unit/test_routers.py`](../backend/tests/unit/test_routers.py)); ningún endpoint necesita Azure para probarse.

## Pruebas

`tests/conftest.py` aísla las pruebas: no leen tu `backend/.env`, no ven credenciales de Azure y fijan el esquema de tags que usan sus fixtures. Cada archivo lo importa también, así que funcionan igual con pytest o ejecutados como script.

```bash
make test               # backend/tests/unit — sin red, sin credenciales
make test-integration   # backend/tests/integration — contra un tenant real
```

| Archivo | Protege |
|---|---|
| `test_shadow_it.py` | La regla de cuatro señales y las claves de custodio |
| `test_tfstate.py` | Que solo se extraigan ids y tipos de los estados, y el cruce con el inventario |
| `test_finops_coverage.py` | Cobertura parcial de costos y showback solo sobre gasto facturado |
| `test_cost_cache_persistente.py` | Persistencia atómica y descarte de caché corrupta o vieja |
| `test_cost_warm_retry.py` | Segunda pasada de la precarga sin contar dos veces |
| `test_chat_cost_coherence.py` | Que el chat y el panel den el mismo costo y no inventen pronósticos |
| `test_contexto_agente.py` | Presupuesto de contexto y tags nulas |
| `test_risk_exposure.py` | Priorización severidad × dinero |
| `test_seguridad_endpoints.py` | Webhook de Teams y validación de comandos de Kubernetes |
| `test_collectors.py` | Ciclo de vida de hallazgos, bajas solo con inventario completo, ventana de costos y que los recolectores no dependan de Azure |
| `contract/test_contrato.py` | El contrato de la capa de proveedores, igual para `AzureProvider` (respuestas grabadas) y el proveedor en memoria |
| `contract/test_azure_grabado.py` | Lo propio de Azure: reglas de NSG, paginación y 403 de Cost Management, reintento, tags nulas |
| `integration/test_inventory_kpis.py` | Equivalencia exacta entre KPIs en KQL y en memoria |

Las pruebas unitarias sustituyen al agente de Azure por dobles en memoria, y también se pueden ejecutar como scripts: `.venv/bin/python tests/unit/test_shadow_it.py`.

### Panel

```bash
make test-web          # Vitest + E2E funcionales (Chromium local)
make test-e2e-docker   # todas las E2E, con regresión visual, en la imagen de Playwright
cd frontend && npm run test:e2e:update   # aceptar un cambio visual intencional
```

- **Vitest** (`src/**/*.test.ts(x)`, jsdom): formato es-CO, la caché de `useApi` (incluida la respuesta tardía que se descarta), el cliente del API y la lógica de los componentes con reglas: permisos por rol, validaciones (aceptar un riesgo exige fecha y justificación; clasificar a mano, un motivo) y lo que se envía al API.
- **Playwright** (`e2e/`): el build de producción con el API simulado en `e2e/mock-api.ts`. Recorre todas las secciones, los roles, los flujos de Cumplimiento y de hallazgos, los estados de error y la vista de teléfono. Una prueba falla si el panel pide un endpoint sin simular o si hay un error en la consola.
- **Datos de prueba** en `src/test/fixtures.ts`, compartidos por Vitest y Playwright y tipados contra `lib/types.ts`: si un contrato cambia, `tsc` falla. Son ficticios (el repositorio es público).
- **Regresión visual** (`e2e/visual.spec.ts`, `@visual`): 12 capturas de las vistas principales, con tema oscuro y teléfono, con reloj y zona horaria fijos. Se generan y comparan dentro de la imagen oficial de Playwright (la misma que usa la CI), porque fuera de ella el renderizado de fuentes cambia. El umbral es de 20 píxeles: el renderizado es determinista y un umbral relativo dejaba pasar cambios de texto visibles. Para aceptar un cambio de diseño, regenerarlas y revisarlas en el diff del PR.

## Calidad

```bash
make lint          # ruff (backend) + eslint (frontend)
make tf-validate   # terraform validate
```

La CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) ejecuta en cada push y PR: ruff y pytest, eslint, Vitest y build del panel, las E2E de Playwright con regresión visual, `terraform fmt -check` y `validate`, gitleaks, `pip-audit` y `npm audit`, y el build de ambas imágenes con escaneo de Trivy. El despliegue continuo está en [`cd.yml`](../.github/workflows/cd.yml) (ver [despliegue](deployment.md#3-desplegar)), y Dependabot propone actualizaciones cada semana.

## Recetas

### Añadir una regla de seguridad

1. Escribe la consulta en `SecOpsService` (o en `kql.py` si el agente también la necesita) proyectando `id`, `name`, `resourceGroup`, `subscriptionId` y los campos que justifiquen el hallazgo.
2. Regístrala en `consultas` y llama a `agregar(...)` con tipo, título, función de severidad y recomendación.
3. Si el costo del recurso es atribuible al hallazgo, no hay que hacer nada más: `RiskService` lo cruza solo. Si no lo es (como en los NSG), márcalo `not_applicable` en `risk_service.py`.
4. Agrega un caso en `tests/unit/test_risk_exposure.py`.

### Añadir una nube

1. Implementa en `app/providers/<nube>/` las interfaces de `app/providers/base.py` que soporte y declara sus capacidades: lo que no soporte debe lanzar `CapacidadNoSoportada`, nunca devolver vacío.
2. Graba respuestas reales anonimizadas de su API en `tests/contract/grabaciones/<nube>/` y escribe su fábrica en `tests/contract/proveedores.py` (escenarios normal, inventario roto, regla sin evidencia y sin IaC).
3. Agrégala a `FABRICAS` en `tests/contract/test_contrato.py`: tiene que pasar la batería sin cambiarla. Lo propio de esa nube va en su propio archivo de pruebas, como `test_azure_grabado.py`.
4. Los recolectores no se tocan.

### Añadir un endpoint

1. Router en `app/routers/<módulo>.py` con `APIRouter(tags=[...])`.
2. Schemas en `app/schemas`.
3. Si es un módulo nuevo, inclúyelo en la tupla de `app/main.py`.
4. Documenta la ruta en [api.md](api.md).

### Cambiar el esquema de tags

Solo configuración: `MANDATORY_TAGS` en `.env` y `mandatory_tags` en Terraform. Corre `make test-integration` para confirmar que los KPIs en KQL y en memoria siguen coincidiendo.

## Frontend

```
frontend/src/
├── App.tsx                 sesión de Entra ID (página de inicio si no hay sesión), layout y enrutamiento por hash por dominio (#/costos/ahorro; ver components/nav.tsx)
├── auth.ts                 MSAL: iniciar y cerrar sesión, token del API y "ver como"
├── styles/tokens.css       tokens de diseño: colores, radios, sombras; modo claro y oscuro
├── styles/app.css          layout y componentes, escritos contra los tokens
├── lib/                    cliente del API con caché (useApi), tipos de los contratos, formato es-CO, markdown
├── state/                  contexto global: alcance de suscripciones, tema, avisos, consola de agentes
├── components/             ui (tarjetas, KPIs, tablas, drawer, modal), charts (SVG), layout (con cerrar sesión), nav, LoginPage
├── test/                   datos ficticios tipados y render con contexto, para Vitest y Playwright
└── modules/<sección>/      una página por sección (overview, assets, inventory, finops, secops, iac, compliance, incidents, kubernetes, notifications, reports, admin…)
```

- **Sin valores sueltos de color**: todo sale de `tokens.css`. El modo oscuro redefine tokens; no hay una segunda hoja de estilos.
- **Contratos tipados** en `lib/types.ts`. `no-explicit-any` es error en ESLint.
- **Gráficos** propios en SVG (`components/charts.tsx`), siguiendo reglas fijas: columnas de 24 px como máximo con extremo redondeado de 4 px, separación de 2 px, cuadrícula de línea fina, tooltip y vista de tabla equivalente. La paleta de datos (slots 1-3) está validada para daltonismo en ambos modos.
- **Estado de carga**: `useApi` muestra lo último cargado mientras refresca (opacidad reducida), sin vaciar la pantalla.
- **Colores de estado reservados** (bueno, aviso, serio, crítico) y siempre con texto: una severidad nunca se comunica solo con color.
