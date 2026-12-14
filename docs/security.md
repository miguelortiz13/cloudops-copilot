# Seguridad

## Modelo de amenazas

La plataforma concentra una vista completa del tenant: inventario, costos, hallazgos de seguridad e identidades que crearon recursos. Quien acceda al API obtiene un mapa de ataque. Los controles se diseñaron alrededor de tres preguntas.

| Activo | Amenaza | Control |
|---|---|---|
| Inventario y hallazgos | Lectura por cualquiera que conozca la URL | Entra ID en el API, CORS restringido, webhook de Teams autenticado |
| Tenant observado | Modificación accidental o maliciosa a través de la plataforma | Identidad con rol `Reader`; ningún endpoint escribe en Azure |
| Clústeres de Kubernetes | Que la plataforma se use para actuar sobre el clúster | La plataforma no entra al clúster: un agente de solo lectura (`get`/`list`, sin secrets) envía su foto |
| Estados de Terraform | Fuga de secretos contenidos en el estado | Solo se extraen `id` y `type`; el resto se descarta sin registrarse |
| Credenciales | Fuga en el repositorio o en la configuración | `.env`, `*.tfvars`, `backend.hcl` y estados ignorados por git; gitleaks en CI; webhooks y claves en Key Vault, leídos por referencia |
| Solicitudes de infraestructura | Que alguien cree recursos sin control | La plataforma no aplica nada: abre un PR con el check `cloudops/guardrails` y el equipo del proyecto revisa, fusiona y aplica ([golden paths](modules/golden-paths.md)) |

## Autenticación del API

Con `AUTH_ENABLED=true` el middleware ([`services/auth.py`](../backend/app/services/auth.py)) exige un bearer token de Microsoft Entra ID y valida firma (JWKS del tenant, con renovación ante un `kid` desconocido), emisor, audiencia (`AZURE_AD_API_CLIENT_ID`) y expiración.

Rutas siempre públicas:

| Ruta | Motivo |
|---|---|
| `/` | Estado básico del servicio |
| `/api/inventory/health` | Health check; no expone secretos |
| `/api/teams/webhook` | Lo invoca Bot Framework, con su propia autenticación |
| `/api/alerts/azure-monitor` | Lo invoca un action group de Azure Monitor, con el mismo token de ingesta en `?token=` (los action groups no envían cabeceras propias) |
| `/mcp` | Servidor MCP: exige su propio token (solo el hash en la base), con perfil, vencimiento y cupo por token |
| `/api/alerts/alertmanager` | Lo invoca Alertmanager: exige `Authorization: Bearer <ALERTS_INGEST_TOKEN>` (comparación en tiempo constante), limita el tamaño y trata el contenido de las alertas como dato para el agente |

El panel obtiene el token con MSAL ([`frontend/src/auth.ts`](../frontend/src/auth.ts)) y lo adjunta a cada llamada mediante `apiFetch`. MSAL se carga de forma dinámica y solo cuando la autenticación está configurada.

**Inicio y cierre de sesión en el panel.** Sin sesión, el panel muestra su página de inicio de sesión ([`LoginPage.tsx`](../frontend/src/components/LoginPage.tsx)); por ahora el único acceso es *Iniciar sesión con Microsoft* (Entra ID). La sesión se guarda en `sessionStorage` (acotada a la pestaña). *Cerrar sesión* (tarjeta de usuario en la barra lateral) olvida el perfil de "ver como", cierra la sesión en Entra ID y vuelve a la página de inicio. Si la sesión vence, el panel pide iniciar sesión otra vez como mucho una vez por minuto, para no entrar en un bucle.

> En local `AUTH_ENABLED=false` facilita el desarrollo. **El despliegue de Terraform siempre lo activa**, y además restringe el inicio de sesión a los usuarios asignados en las dos app registrations (`app_role_assignment_required`): una cuenta del tenant sin asignación no obtiene token ni en el panel ni desde la CLI.

### Registro de aplicaciones en Entra ID

1. **API**: App Registration con un scope expuesto `access_as_user`. Su client id es `AZURE_AD_API_CLIENT_ID`.
2. **Panel**: App Registration tipo SPA con redirect URI a la URL de la Static Web App y permiso delegado sobre el scope del API. Su client id es `VITE_AZURE_AD_CLIENT_ID`; `VITE_API_SCOPE=api://<client id del API>/access_as_user`.

## Autorización por rol

Autenticarse solo prueba quién eres. Lo que puedes hacer depende del **grupo de seguridad de Entra ID** al que perteneces. Terraform crea un grupo por rol y define sus miembros con la variable `role_members`:

| Grupo de Entra ID | Rol |
|---|---|
| `CloudOps Copilot <ambiente> - Administradores` | Administrador |
| `CloudOps Copilot <ambiente> - Operadores` | Operador |
| `CloudOps Copilot <ambiente> - Lectores` | Lector |

El token del API lleva los grupos del usuario (claim `groups`, con `groupMembershipClaims = SecurityGroup`). [`app/core/authz.py`](../backend/app/core/authz.py) los traduce con los object ids que recibe en `AUTHZ_GROUP_ADMIN`, `AUTHZ_GROUP_OPERATOR` y `AUTHZ_GROUP_READER`. También cuentan los app roles `CloudOps.*` del token, y gana el rol mayor.

**Por qué grupos y asignación por usuario a la vez.** El tenant está en Entra ID Free, que no permite asignar grupos a una aplicación (eso requiere P1 o P2). Por eso Terraform asigna al API (con el app role mínimo, Reader) y al panel a cada miembro de los grupos: la asignación abre la puerta y el grupo decide el rol. Si alguien se agrega a un grupo solo desde el portal, obtiene el rol pero no el acceso; hay que agregarlo en `role_members`. Con P1 se podría asignar el grupo directamente y quitar esa duplicación.

| Rol | Grupo | Puede |
|---|---|---|
| Lector | Lectores | Todo lo que lee: inventario, costos, seguridad, IaC, cumplimiento y chat |
| Operador | Operadores | Además gestionar hallazgos (asumir, aceptar riesgos), clasificar activos a mano, ejecutar la sincronización, usar el chat de Kubernetes (responde sobre la foto del clúster, no ejecuta nada) y enviar alertas de prueba a Teams |
| Administrador | Administradores | Además ver la auditoría, las cuentas conectadas con sus permisos efectivos y el estado de la base, y reiniciar el cliente de Kubernetes |

- Un usuario asignado sin grupo ni app role es **lector**: tener acceso nunca implica poder escribir. Un grupo que no esté configurado en `AUTHZ_GROUP_*` no da permisos.
- El backend decide (403). El panel solo oculta o desactiva lo que el rol no permite, para no ofrecer acciones que fallarían.
- Con `AUTH_ENABLED=false` (desarrollo local) todo el mundo es administrador, y el panel lo muestra como "sin autenticación".

## Auditoría

Toda acción que cambia algo o actúa sobre la nube queda registrada: cambios de estado de hallazgos, clasificaciones manuales de activos, sincronización, comandos del agente de Kubernetes, alertas de prueba a Teams y reinicio de clientes. Se guarda quién la hizo (UPN y object id del token), con qué rol, sobre qué objeto, con qué resultado y con qué detalle.

- Va siempre al log como una línea JSON (`[audit] {...}`) y, si hay base, a la tabla `audit_log`. Los administradores la ven en **Administración → Actividad de usuarios** (`GET /api/admin/audit`).
- La URL de un webhook de Teams es una credencial: solo se audita su host.
- Un fallo al auditar no bloquea la acción; queda en el log.
- Los intentos denegados (403) quedan en el log, no en la base, para que nadie pueda despertarla a voluntad con peticiones prohibidas.

## Webhook de Teams

`/api/teams/webhook` valida en cada actividad el JWT que firma Bot Framework ([`services/bot_auth.py`](../backend/app/services/bot_auth.py)):

- firma contra las llaves públicas del emisor (`https://api.botframework.com` y los emisores del tenant, porque el bot es `SingleTenant`);
- audiencia igual a `MICROSOFT_APP_ID`;
- expiración;
- coincidencia del `serviceUrl` de la actividad con el del token.

Sin esta validación el endpoint entregaría el inventario a cualquiera que conociera la URL. Se controla con `BOT_AUTH_ENABLED` (activo por defecto).

## CORS

Solo los orígenes de `ALLOWED_ORIGINS` (o `FRONTEND_URL` y los puertos de desarrollo) pueden llamar al API. Nunca se usa `*` junto con `allow_credentials`. El middleware CORS se registra después del de autenticación para que las respuestas `401` también lleven cabeceras CORS y el navegador pueda leer el motivo.

## Agente de Kubernetes

Los clústeres se leen con un **agente de solo lectura dentro del clúster** que envía una foto a la plataforma: la plataforma no entra al clúster ni ejecuta nada en él. Sus permisos, qué datos viajan (incluidas las últimas líneas de log enmascaradas de los pods con problemas) y cómo revocar su credencial están en [Kubernetes](modules/kubernetes-sre.md#seguridad). El camino anterior, que ejecutaba `kubectl` con AKS Run Command, se retiró.

## Lectura de estados de Terraform

Un estado contiene los atributos completos de cada recurso, incluidas llaves de acceso y cadenas de conexión. `TfStateService` descarga cada estado en memoria, extrae **solo** `id` y `type` y descarta el resto sin registrarlo ni cachearlo (`tests/unit/test_tfstate.py::test_solo_se_extraen_ids_y_tipos`). Basta `Storage Blob Data Reader`; no le des escritura.

## Gestión de secretos

- Local: `backend/.env` (ignorado por git).
- Azure: **no hay secretos de Azure**. El API usa una identidad administrada asignada por el usuario (Reader y Storage Blob Data Reader).
- Las credenciales de terceros (clave del modelo, webhook general y canales por área, llave de la GitHub App, token de ingesta de alertas) viven en **Key Vault** con RBAC: la identidad de las apps tiene *Key Vault Secrets User* y las Container Apps los leen por referencia sin versión, así que rotar un secreto no exige redesplegar Terraform. Quien aplica Terraform los entrega como `TF_VAR_*`, nunca en archivos.
- Azure OpenAI se usa sin claves: solo Entra ID con la identidad del API (*Cognitive Services OpenAI User*).
- CI: [gitleaks](https://github.com/gitleaks/gitleaks) analiza cada push y PR.

## Endurecimiento de la infraestructura

- Container App con ingress HTTPS y sin acceso de administración expuesto.
- Storage con TLS 1.2 mínimo y sin acceso público a blobs.
- Contenedor del backend con usuario sin privilegios (`uid 10001`).
- nginx del panel (Docker) con `X-Content-Type-Options`, `X-Frame-Options` y `Referrer-Policy`.
- Static Web App con cabeceras en [`staticwebapp.config.json`](../frontend/public/staticwebapp.config.json): CSP restrictiva (scripts solo propios; conexiones solo al API en Container Apps y a Entra ID), HSTS, `X-Frame-Options: DENY`, `Referrer-Policy` y `Permissions-Policy`. Verificada con el emulador de Static Web Apps: cero violaciones de CSP.
- Imagen del API en GHCR, escaneada con Trivy en cada PR, firmada con Cosign y con SBOM atestado.
- **Variante privada** (plan 15, `private_network = true`): entorno de Container Apps interno, base, storage y Azure OpenAI sin acceso público y solo por endpoint privado, y Front Door Premium con WAF (reglas administradas y bots) como única entrada. Aceptada en un qa efímero el 14-dic-2026 ([despliegue privado](deployment.md#despliegue-privado-plan-15)).

## Cadena de suministro

| Control | Dónde |
|---|---|
| Vulnerabilidades en dependencias de Python | `pip-audit` en CI |
| Vulnerabilidades en dependencias de npm | `npm audit --audit-level=high` en CI |
| Vulnerabilidades en la imagen | Trivy en CI (altas y críticas con corrección disponible) |
| Actualizaciones | Dependabot semanal para pip, npm, Actions, Docker y Terraform |
| Secretos en el código | gitleaks sobre todo el historial |
| Despliegue sin secretos | OIDC de GitHub Actions a una identidad con permisos solo sobre el grupo de recursos |

## Riesgos aceptados

| Riesgo | Por qué se acepta | Cómo se mitiga |
|---|---|---|
| Azure SQL admite conexiones desde cualquier servicio de Azure (regla `AllowAzureServices`, 0.0.0.0), en el laboratorio | Container Apps de consumo no tiene IPs de salida fijas ni red virtual; un endpoint privado tiene costo fijo. La variante privada lo elimina | Autenticación solo con Entra ID (sin usuarios SQL ni contraseñas): conectarse exige un token de una identidad con usuario en la base. TLS 1.2 mínimo. Las IPs de administración se abren por ejecución (`scripts/db-bootstrap.sh`) y se cierran al terminar |
| La cuenta de almacenamiento de datos admite acceso de red público (señalado por Infracost) | Container Apps en plan de consumo sin red virtual monta Azure Files por el endpoint público; desactivarlo rompe el almacenamiento de la plataforma | Acceso solo con la llave de la cuenta (que Terraform entrega a la Container App), TLS 1.2 mínimo y sin blobs públicos. La alternativa, un entorno con red virtual y endpoint privado, tiene costo fijo y es la variante privada del [plan 15](plan/15-adaptacion-azure-empresarial.md) |

## Reportar una vulnerabilidad

Ver [SECURITY.md](../SECURITY.md).

## Acceso por área y por equipo

Fase 8.1 del [plan 13](plan/13-areas-y-self-service.md), en [`app/core/acceso.py`](../backend/app/core/acceso.py). **Se enciende** con `profiles_enabled` en Terraform, que define `AUTHZ_AREAS` (grupo de Entra ID → área) y `AUTHZ_TEAMS` (grupo → equipo y su alcance) y después asigna a los miembros a las aplicaciones; sin ellas rige solo el rol de siempre. Encendido, estar asignado a la aplicación ya no da acceso a datos: hace falta un grupo. Los grupos de Administradores, Operadores y Lectores ven todo, con su rol.

- **Cerrado por defecto.** El control corre antes de cada ruta. Toda ruta está clasificada en `REGLAS` (dominio, capacidad o solo administradores); una que no lo esté se rechaza y una prueba falla. Un JSON mal escrito no da acceso a nadie más que a los grupos de rol.
- **Áreas.** Su nivel en el dominio se traduce al rol que ya exigen las rutas (ver: lector; gestionar: operador; administrar: administrador). Aprobar excepciones es de cumplimiento, no de seguridad. Emitir tokens MCP es solo de administradores.
- **Equipos.** Solo alcanzan `RUTAS_DE_EQUIPO`, de solo lectura, que filtran por la tag `Project`, las cuentas o los namespaces del equipo (en Kubernetes manda el namespace, no la tag). Lo ajeno responde 404. Un incidente que mezcla namespaces de varios equipos no se muestra a ninguno.
- **IA y MCP.** Cada perfil tiene solo las herramientas de sus dominios; las de un equipo llevan el alcance fijado en el servidor, que el modelo no puede pasar ni quitar. Sin motor de herramientas, el chat no responde a un perfil limitado (el agente anterior ve todo). Un token MCP puede emitirse para un área o un equipo.
- **Ver como.** Un administrador (nadie más) puede mirar el panel como un área o un equipo con la cabecera `X-Ver-Como`. Solo reduce lo que ve: el servidor aplica el acceso del perfil y rechaza toda escritura, salvo el chat. Sigue siendo quien es (los pendientes son los suyos) y cada carga del panel queda en la auditoría como `acceso.ver_como`.
- **Acceso temporal** (*Plataforma → Accesos temporales*, fase 8.4). Cualquiera con perfil limitado, o sin perfil, pide un área o un equipo por 1 a 72 horas con un motivo. Lo aprueba un administrador que ve todo (no con *Ver como*) y nunca quien lo pidió; las horas cuentan desde la aprobación y el acceso vence solo, sin un job. El perfil se suma al de sus grupos en el mismo punto de control (API, chat y panel). Pedir, aprobar, rechazar y revocar quedan en la auditoría (`acceso.*`) con quien pidió y quien decidió. Las solicitudes pendientes aparecen en *Mis pendientes* de los administradores. Hasta 3 pendientes por persona. Un cambio tarda hasta un minuto en llegar a otra réplica del API (caché en memoria); revocar en la misma réplica rige al instante. Por el mismo camino se pide una **cuota mayor de IA** (×2 o ×5 del cupo por hora y por día), que puede pedir también quien ve todo.
- **Revisión trimestral de accesos** (*Plataforma → Accesos temporales → Revisión de accesos*). Por cada grupo de rol, área y equipo, quién está según Entra ID (Microsoft Graph con la identidad del API: `access_review_enabled = true` en Terraform le da `GroupMember.Read.All`, que permite leer la membresía de todos los grupos del tenant), más los accesos temporales vigentes y los tokens MCP con perfil. Confirma o marca *quitar* un administrador o un miembro del mismo grupo de área o equipo, nunca sobre sí mismo; los grupos de rol, solo un administrador. *Quitar* no toca Entra ID: queda en *Mis pendientes* del administrador hasta que la persona sale del grupo en Terraform. Lo que falta revisar en el trimestre aparece en *Mis pendientes*, con más urgencia el último mes. Cada decisión queda en la auditoría (`acceso.revision.*`). Sin el permiso de Graph, la página lo dice y no deja decidir.

**Prueba con usuarios sintéticos (14-dic-2026).** Un usuario por área y por equipo contra el API real: cada área entra solo a sus dominios y capacidades; nexpos y sspm ven solo lo suyo en recursos, hallazgos, incidentes y solicitudes, y tampoco lo cruzan por el chat ni por MCP; un usuario sin grupo no obtiene token (AADSTS50105).

Límites: un equipo no gestiona incidentes todavía, solo los ve, y el texto del diagnóstico de un incidente suyo puede mencionar el estado general del clúster. Los datos del inventario necesitan una recolección con esta versión para traer la tag `Project`; hasta entonces un equipo no ve recursos.
