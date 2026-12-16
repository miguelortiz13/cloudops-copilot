# Kubernetes

Código: [`k8s-agent/`](../../k8s-agent) (agente), [`services/k8s_fleet.py`](../../backend/app/services/k8s_fleet.py) (incidencias), [`routers/k8s.py`](../../backend/app/routers/k8s.py) y la página *Kubernetes* del panel. Diseño y partes pendientes: [plan del módulo](../plan/08-kubernetes.md).

La plataforma ve cada clúster a través de un **agente de solo lectura que corre dentro de él**. Cada 5 minutos el agente arma una foto del estado y la sube a Azure Storage; la plataforma nunca entra al clúster. Así funciona igual en AKS, EKS o un clúster fuera de la nube (homelab con k3s, kubeadm, Talos, RKE2…), sin abrir puertos ni exponer el API server.

## Qué muestra

- **Flota**: todos los clústeres con su distribución, versión, **fin de soporte** (vigente, vence en menos de 90 días o sin soporte), el último parche disponible de su versión, nodos listos, salud y la antigüedad de la última foto. Elegir uno abre su detalle.

- **Detalle de cada clúster** con nodos listos, pods en ejecución y score de salud (0-100). Si la foto tiene más de 15 minutos, el panel avisa que el agente dejó de reportar.
- **Incidencias**, con severidad y el siguiente paso sugerido:

| Incidencia | Severidad |
|---|---|
| Nodo que no está `Ready` | Crítica |
| Nodo con `MemoryPressure`, `DiskPressure`, `PIDPressure` o `NetworkUnavailable` | Alta |
| Pod en `CrashLoopBackOff`, `OOMKilled`, `ImagePullBackOff`, `ErrImagePull` o error de configuración del contenedor | Alta; crítica con más de 10 reinicios |
| Pod `Pending`, `Failed` o `Unknown` por más de 10 minutos | Alta (media si es de un Job) |
| Pod con más de 5 reinicios y el último hace menos de una hora, salvo que ese último lo causara un reinicio del nodo (motivo `Unknown`: el contador es acumulado y un clúster apagado o un nodo actualizado no es la app fallando), o en ejecución pero no listo por más de 10 minutos; pod desalojado | Media |
| Deployment, StatefulSet o DaemonSet con menos réplicas listas que las deseadas | Alta si no tiene ninguna; media si tiene algunas |
| Servicio con selector y sin ningún endpoint listo | Media |

- **Nodos** (estado, roles, versión, arquitectura, CPU y memoria), **cargas** (las degradadas primero), **pods con problemas** con sus últimas líneas de log (*Ver log*) y los **eventos de advertencia** más recientes.

El score resta 25 por incidencia crítica, 10 por alta y 4 por media.

## Fin de soporte

La versión del API server se compara con el calendario oficial de Kubernetes ([endoflife.date](https://endoflife.date/kubernetes), tabla `SOPORTE` en `services/k8s_fleet.py`): cada versión menor tiene unos 14 meses de parches. Un clúster sin soporte, o al que le quedan menos de 90 días, es además un hallazgo (`k8s.cluster.unsupported-version`, alta o media; ISO A.8.8). AKS y EKS tienen calendarios propios, en general más largos: para ellos el aviso puede llegar antes de tiempo. Una versión que no está en la tabla se muestra *sin dato*, nunca como vigente; la tabla se actualiza al salir cada versión menor.

## AKS, EKS y clústeres privados

El agente es el mismo en cualquier clúster: solo usa el API estándar de Kubernetes desde adentro. En AKS y EKS se instala igual que en un homelab; los clústeres privados funcionan porque la conexión sale del clúster hacia Azure Storage y no al revés. La plataforma ya no usa AKS Run Command: se retiró con la parte 5 del [plan](../plan/08-kubernetes.md).

## Hallazgos de seguridad

El job diario guarda cada clúster como una cuenta (`kubernetes:cluster/<nombre>`) y el clúster, sus nodos y sus cargas en el inventario (pasos `inventory_kubernetes` y `findings_kubernetes`). Sobre las banderas de seguridad de cada carga evalúa 12 reglas mapeadas a CIS Kubernetes 1.9.0 e ISO 27001: versión sin soporte y, en cada carga, contenedores privilegiados, namespaces del nodo compartidos, hostPath, escalada de privilegios, root, sin límites de recursos, imágenes `latest`, credenciales en claro en variables de entorno, sin probes, sin PodDisruptionBudget (con 2 o más réplicas) y sin autoescalado. Las cuatro últimas, desde el agente 1.5.0, alimentan también el scorecard de cada servicio del [catálogo](inventory-governance.md#catálogo-de-servicios) ([detalle](compliance.md#reglas-de-kubernetes-cis-kubernetes-benchmark-190)).

Los hallazgos aparecen en *Seguridad → Gestión de hallazgos* con el mismo ciclo de vida que los de Azure y AWS (asumir, aceptar con vencimiento, resolverse solos al corregir la carga), se filtran por el clúster en el selector de cuentas y cuentan para *Cumplimiento*, donde aparece el marco CIS Kubernetes. Los namespaces del sistema no se evalúan (`K8S_EXCLUDED_NAMESPACES`).

## Logs de los pods con problemas

En cada foto, el agente agrega las últimas 40 líneas de hasta 10 pods con problemas (CrashLoop, OOMKilled, error de imagen o de configuración, reinicios sin estar listo, o fallidos). Si el contenedor se reinició, toma las de la **ejecución anterior**, que es donde está el error. Antes de enviar enmascara lo que parece una credencial (`password=`, `token:`, `api_key=`, `Authorization: Bearer …`, llaves de AWS) y corta cada línea a 300 caracteres.

Las líneas salen del clúster hacia el almacenamiento de la plataforma. Si tus aplicaciones escriben datos sensibles en sus logs, desactívalo con `INCLUDE_LOGS=false` en el Deployment del agente.

## Avisos

El job `k8s-watch` revisa las fotos cada 10 minutos (`kubernetes_watch_cron`) y avisa al mismo webhook de los [avisos](notifications-reports.md) (Discord, Slack o Teams):

| Aviso | Cuándo |
|---|---|
| Incidencia nueva | Una incidencia de las severidades que avisa el clúster (por defecto crítica y alta) aparece en dos fotos seguidas. Así no avisa de un pod que solo estaba arrancando ni de un despliegue en curso |
| Resuelta | La incidencia avisada deja de aparecer (si se silencia, sale sin este aviso) |
| El agente dejó de reportar | La última foto tiene más de 15 minutos (ajustable en *Plataforma → Ajustes*) (nodo apagado, clúster detenido o sin salida a Internet) |
| El agente volvió a reportar | Llega una foto nueva después del aviso anterior |

Cada aviso sale una sola vez; el estado vive en el File Share (`k8s_watch.json`), sin abrir la base. Entre que aparece un problema y llega el aviso pasan entre 10 y 20 minutos. El job solo existe si hay clústeres y webhook configurados, y cuesta unos segundos de 0,25 vCPU por ejecución, dentro del cupo gratuito.

## Historial de incidencias

`k8s-watch` lleva la historia de **todas** las incidencias del clúster, también las que no se avisan o están silenciadas: cuando una aparece en la foto anota su inicio; cuando deja de aparecer, su fin y su duración, en `DATA_DIR/k8s_historial/<clúster>.jsonl` (sin abrir la base). El detalle del clúster muestra las abiertas y las cerradas de 7, 30 o 90 días con la mediana de duración. La precisión es de unos 10 minutos, lo que tarda `k8s-watch` en volver a mirar. API: `GET /api/activos/kubernetes/{clúster}/historial?dias=`.

## Gestionar incidencias

Desde la tabla de incidencias, un operador puede:

- **Abrir incidente**: crea un incidente (fuente `kubernetes`) con la incidencia tal como está en la foto actual y el agente lo diagnostica como si hubiera llegado de Alertmanager. Si ya hay uno vivo para la misma incidencia, lleva a ese. Sirve para clústeres sin Alertmanager.
- **Silenciar**: un silencio con el clúster, el namespace y el objeto ya puestos ([silencios](incidents.md#silencios)). La incidencia sigue a la vista, atenuada y con su vencimiento, pero no resta salud ni se avisa.

### Ajustes del clúster

Al final del detalle de cada clúster (los cambia un administrador; viven en `DATA_DIR/ajustes.json`, que lee `k8s-watch` sin abrir la base):

| Ajuste | Por defecto | Qué hace |
|---|---|---|
| Namespaces ignorados | ninguno | Sus pods, cargas y servicios no generan incidencias |
| Reinicios | 5 | Más que esto, con el último en la última hora, es "reinicios frecuentes" |
| Gracia de un pod nuevo | 10 min | Antes, un pod pendiente o sin estar listo se considera arrancando |
| Avisar y severidades | sí; crítica y alta | Si `k8s-watch` avisa de este clúster y de qué severidades |

Lo que no se puede elegir por clúster es el canal: todos avisan al mismo webhook, porque la URL es una credencial y vive como secreto en Azure, no en un archivo que se edita desde el panel.

## Chat SRE

El agente *Kubernetes* de la consola (rol operador) responde sobre la última foto: incidencias, pods con problemas y sus logs, cargas degradadas, nodos y eventos. Explica la causa probable citando la evidencia y sugiere comandos `kubectl`; no ejecuta nada en el clúster. Si hay varios clústeres, usa el que nombre la pregunta o el primero que reporte. Sin modelo de lenguaje responde con las incidencias y su siguiente paso.

## Conectar un clúster

1. **Declararlo en Terraform** (`terraform.tfvars`):

    ```hcl
    kubernetes_clusters = ["homelab"]
    ```

    Exporta antes `TF_VAR_notify_webhook_url` (ver [operación](../operations.md#cambios-de-infraestructura)) y aplica. Se crean el contenedor `k8s-homelab`, su SAS de solo escritura y el permiso de lectura del API.

2. **Obtener la URL de subida** (es una credencial: no la pegues en chats ni en el repositorio):

    ```bash
    terraform output -json kubernetes_agent_upload_urls | jq -r .homelab
    ```

3. **Crear el secret y desplegar el agente** en el clúster:

    ```bash
    kubectl create namespace cloudops
    kubectl -n cloudops create secret generic cloudops-agent \
      --from-literal=cluster-name=homelab \
      --from-literal=upload-url="<URL del paso 2>"
    kubectl apply -k k8s-agent/
    ```

4. **Comprobar**: `kubectl -n cloudops logs deploy/cloudops-agent` muestra `foto subida` cada 5 minutos, y el clúster aparece en *Kubernetes* en el panel.

Para ver la foto sin subirla: `kubectl -n cloudops exec deploy/cloudops-agent -- python /agent/agent.py --print`.

### Requisitos del clúster

- Salida HTTPS hacia `*.blob.core.windows.net`. Si sale por un proxy, agrega `HTTPS_PROXY` al Deployment; el agente no usa el proxy para hablar con el API del clúster.
- Poder descargar la imagen oficial `python:3.13-alpine` (arm64 y amd64).
- Unos 10m de CPU y 48 MiB de memoria.

## Seguridad

| Control | Detalle |
|---|---|
| Solo lectura | El ClusterRole tiene `get` y `list` sobre nodos, namespaces, pods, servicios, eventos, cargas de `apps` (incluidos los ReplicaSets, para el historial de despliegues), EndpointSlices y, desde 1.5.0, PodDisruptionBudgets y HorizontalPodAutoscalers, y `get` sobre `pods/log`. Nunca lee `secrets` ni `configmaps` |
| Poco y nada sensible en la foto | Por pod solo viaja el estado y el dueño; por carga, la imagen de cada contenedor y banderas de seguridad (privilegiado, límites, usuario no root, escalada, namespaces del nodo, si monta hostPath). Desde el agente 1.3.0, de los Deployments cambiados en las últimas 48 h viajan sus dos últimas revisiones (número, hora, imágenes y réplicas listas): el diagnóstico de incidentes las usa para saber qué cambió. Desde 1.5.0, si cada contenedor tiene probes, si su carga tiene PDB y autoescalado, y el **nombre** (nunca el valor) de las variables con nombre de credencial y valor literal. Ni valores de variables de entorno, ni comandos, ni rutas montadas. Los logs de los pods con problemas van enmascarados y se pueden desactivar (`INCLUDE_LOGS=false`) |
| Contenedor endurecido | Sin root (UID 65534), sistema de archivos de solo lectura, sin capacidades, sin escalada de privilegios, `seccomp` por defecto |
| Credencial mínima | Cada clúster tiene su propio contenedor y una SAS que solo puede crear y escribir en él: no puede leer ni listar nada. Vence en `kubernetes_agent_sas_expiry` |
| Revocar | Rotar la clave de la cuenta de almacenamiento invalida todas las SAS; después, `terraform apply` y actualizar el secret en cada clúster |
| Sin código externo | El agente es un script con la biblioteca estándar de Python, legible en el repositorio y montado como ConfigMap |

## Costo

288 escrituras al día por clúster y unos KB por foto (comprimida): centavos al mes. El API solo lee la foto cuando alguien abre la página; ni el API ni la base se despiertan por los envíos del agente.
