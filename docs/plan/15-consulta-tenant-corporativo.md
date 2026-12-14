# Consulta al tenant corporativo (plan 15)

Para responder las decisiones abiertas del [plan 15](15-adaptacion-azure-empresarial.md#decisiones) sin adivinar. Se pega
tal cual a un agente (Claude Code u otro) en una sesión **con la cuenta de la empresa**, con `az login` hecho y, si hay
clústeres, acceso de lectura a ellos. El agente solo lee; el resultado se trae de vuelta a esta conversación sin
identificadores.

---

```text
Necesito un relevamiento de SOLO LECTURA de este tenant de Azure para dimensionar una plataforma interna de operaciones
en la nube (inventario, costos, seguridad, cumplimiento, incidentes y Kubernetes), que se desplegará con red privada
(VNet, endpoints privados) y Front Door como única entrada.

Reglas:
- No crees, cambies ni borres nada (ni en Azure, ni en Entra ID, ni en los clústeres). Solo comandos de lectura:
  az ... list/show, az graph query, az rest GET, kubectl get. Si algo pide permisos que no tengo, anótalo y sigue.
- No me muestres secretos, claves, cadenas de conexión ni tokens.
- En el informe final NO pongas IDs de suscripción ni de tenant, nombres de personas, correos, IPs públicas ni nombres
  internos sensibles: usa cantidades, tipos y nombres genéricos (p. ej. "sub-prod-1"). Lo que no puedas averiguar,
  márcalo como "sin acceso" o "desconocido", no lo supongas.

Responde estas preguntas, cada una con el comando usado y la evidencia resumida:

1. Volumen
   - Cuántas suscripciones hay y cuántas veo; cuántos management groups y su profundidad.
   - Cuántos recursos en total (az graph query: Resources | summarize count()) y los 15 tipos más comunes.
   - Cuántos grupos de recursos y cuántos recursos tienen tags de dueño/equipo/producto (qué claves de tag se usan).
2. Facturación
   - Tipo de acuerdo (EA, MCA o pago por uso): az billing account list (agreementType).
   - Si ya existen exportaciones de Cost Management (az costmanagement export list por suscripción o scope de
     facturación) y a qué storage van; si hay presupuestos configurados.
3. Kubernetes
   - Cuántos clústeres AKS hay, versión, nodos por clúster y si alguno tiene versión fuera de soporte.
   - Si usan Azure Monitor managed Prometheus (workspace de Azure Monitor) y/o Container Insights (addon omsagent /
     ama-logs), y a qué Log Analytics workspaces envían.
   - Si hay clústeres fuera de Azure conectados con Azure Arc.
4. Red
   - Topología: hub-spoke, Virtual WAN u otra; cuántas VNets y sus rangos de direcciones (para elegir un rango que no
     choque; reporta los rangos sumarizados, p. ej. 10.0.0.0/8 ocupado en tal medida).
   - Si hay ExpressRoute o VPN gateway.
   - Si las zonas DNS privadas (privatelink.*) están centralizadas en una suscripción de conectividad.
   - Si alguna Azure Policy prohíbe endpoints públicos, exige endpoints privados o restringe regiones/SKUs.
   - Si ya existe Azure Front Door o Application Gateway con WAF compartido.
5. Seguridad y cumplimiento
   - Planes de Defender for Cloud activos por suscripción y el Secure Score.
   - Iniciativas de Azure Policy asignadas (nombre y alcance) y el porcentaje de cumplimiento.
   - Si hay alertas de Azure Monitor configuradas y adónde notifican (action groups: tipo, no destinos).
6. Identidad (Entra ID)
   - Si mi cuenta puede registrar aplicaciones y crear grupos de seguridad, o si eso lo hace otro equipo.
   - Si existe un proceso para dar permisos de Graph (User.Read.All, GroupMember.Read.All) a una aplicación.
   - Si hay Conditional Access que exija dispositivo administrado o ubicación para entrar a aplicaciones internas.
7. Servicios para la plataforma
   - Regiones permitidas/preferidas; si Azure OpenAI está habilitado y en qué regiones/modelos (y cuota disponible).
   - Si se permite Azure SQL Database, Container Apps y Key Vault, o hay una lista de servicios aprobados.
   - Si los repositorios de producto están en GitHub (organización empresarial) y si se permiten GitHub Apps.

Formato del informe: una sección por número con una tabla "Pregunta | Respuesta | Evidencia (comando)". Al final, un
resumen de 10 líneas con: tipo de facturación, volumen (suscripciones, recursos, clústeres), red recomendada para la
plataforma (rango de VNet libre, si las DNS privadas son centrales), restricciones de Policy que afecten el despliegue y
lo que no se pudo consultar por permisos.
```
