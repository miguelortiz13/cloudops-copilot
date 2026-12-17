# Continuidad y recuperación ante desastres

Código: [`dominios/operacion/continuidad.py`](../../backend/app/dominios/operacion/continuidad.py), [`dominios/operacion/api.py`](../../backend/app/dominios/operacion/api.py) y la página *Operación → Continuidad*. Diseño y entregas: [plan 16](../plan/16-incidentes-y-continuidad.md).

El BIA, el BCP y el DRP de una empresa suelen existir solo como documentos. Este módulo los vuelve operables: cada valor del BIA se vuelve un objetivo por servicio, y la plataforma muestra cuánto de ese objetivo está **demostrado**. El indicador del módulo es cuántos servicios pasan de *documentado, no probado* a *probado con evidencia*.

## BIA por servicio (10.1)

Cada servicio del catálogo puede tener su BIA (tabla `service_continuity`):

| Campo | Qué es |
|---|---|
| Nivel | `N1` crítico, `N2` importante, `N3` estándar. Sale del BIA, no lo impone la plataforma |
| RTO | Tiempo para recuperar el servicio. En minutos o `30m`, `4h`, `1d` |
| RPO | Pérdida de datos tolerable; `0` si no se tolera ninguna |
| MTPD | Tiempo máximo tolerable de interrupción (opcional); no puede ser menor que el RTO |
| Sector salud | Su evidencia se guardará 10 años en lugar de 2 (bóveda, 10.3) |
| Depende de | Otros servicios del catálogo |
| Ref. BIA y DRP | Sección del documento de donde salen los valores y su procedimiento de recuperación |
| Revisado | Última revisión del BIA para el servicio; pasado un año se marca *por revisar* (ISO 22301, 8.2.2) |

La pantalla avisa cuando un servicio depende de otro **más lento** que su propio RTO (`Pagos` con RTO de 1 h no puede volver si su base tarda 4 h) o de uno **sin BIA**.

### Importar el BIA

*Importar BIA* recibe la tabla del BIA en CSV (coma o punto y coma, como la exporta Excel) o pegada. Columnas reconocidas, sin importar mayúsculas ni tildes: `Servicio`, `Proyecto`, `Nivel`, `RTO`, `RPO`, `MTPD`, `Salud`, `Depende de`, `Ref BIA`, `Ref DRP`, `Revisado`, `Dueño`. Ejemplo con datos ficticios: [`ejemplos/bia-ejemplo.csv`](../ejemplos/bia-ejemplo.csv).

- Primero una **vista previa**: qué servicios se crean, cuáles se actualizan y los errores por fila.
- **Todo o nada**: con un error no se guarda ninguna fila.
- Un servicio que no está en el catálogo se crea si su fila trae el proyecto (tag `Project`).
- Cada cambio queda en *Plataforma → Auditoría* (`continuidad.bia`, `continuidad.importar`).

## Postura de respaldo (10.2)

El paso diario `respaldo` lee de Resource Graph, en dos consultas para todas las suscripciones y solo con permiso de lectura:

| Recurso | Qué cuenta como protegido | Otra región |
|---|---|---|
| VM | Elemento protegido en una bóveda de Recovery Services (no detenido) | — |
| Cuenta de almacenamiento | Elemento en una bóveda (Recovery Services o Backup) | Replicación GRS, RA-GRS, GZRS o RA-GZRS |
| Base de Azure SQL | Siempre: restauración a un punto, RPO de 10 min | Redundancia del respaldo `Geo` o `GeoZone` |
| Cosmos DB | Siempre: modo continuo o periódico (RPO = su intervalo) | Más de una región |
| PostgreSQL y MySQL flexibles | Siempre: respaldo automático (se guarda su retención) | Respaldo geo-redundante |
| Bóvedas | — | Se guardan su inmutabilidad y su borrado suave |

Con el BIA de cada servicio (un recurso es del servicio como en el catálogo: tag `Project`, producto o tag `Service`; si es de varios, manda el más exigente) salen las reglas `dr.*` en *Riesgo → Hallazgos*, con el mismo ciclo de vida que las demás ([reglas](compliance.md#reglas-de-continuidad)). En *Continuidad*, la columna *Respaldo* muestra cuántos recursos de datos del servicio están protegidos, y su detalle, por recurso: la protección, el último respaldo, el **RPO real** contra el objetivo y si hay copia en otra región. Las bóvedas sin inmutabilidad o sin borrado suave aparecen arriba.

**RPO real**: el que da la protección (10 min en SQL, el intervalo de Cosmos DB periódico) o, con respaldos por instantánea, la edad del último respaldo exitoso.

Pendiente: la retención contra la política (`dr.backup.retention-below-policy`) llega con las políticas de retención por nivel; las reglas de pruebas (`dr.test.*`), con 10.4.

## Bóveda de evidencia y bitácora (10.3)

Cada servicio tiene su *Bitácora* en *Continuidad*: la evidencia que lo respalda y lo que se decidió, comunicó o verificó, en orden.

**Evidencia.** Un operador sube un archivo (adjunto, reporte, plan aprobado o exportación; hasta 25 MB). La plataforma:
- calcula su SHA-256 y lo guarda en la base con quién lo subió y cuándo;
- lo escribe en un contenedor de Blob Storage con **política de inmutabilidad**: `evidencia-2a` (2 años) o, si el servicio es del sector salud, `evidencia-10a` (10 años). Hasta que venza nadie lo puede borrar ni cambiar;
- nunca sobrescribe: el nombre del blob lleva el hash y la escritura falla si ya existe. El mismo archivo subido dos veces es el mismo blob con dos registros;
- deja una entrada en la bitácora.

*Verificar* vuelve a leer el archivo y compara el hash; el resultado queda en la bitácora y en la pieza (*Coincide* o *No coincide*). *Descargar* entrega el archivo siempre como descarga, nunca para abrir en el navegador, y queda en la auditoría. No hay ruta para borrar ni editar evidencia ni bitácora.

**Bitácora.** Entradas de tipo nota, decisión o comunicación (por ejemplo, *se informó al cliente*), más las que agrega la plataforma (evidencia subida, verificaciones). Solo se agregan. La evidencia y la bitácora guardan el slug del servicio, no una referencia: si el servicio se quita del catálogo, siguen diciendo de cuál eran.

**Infraestructura** (`infra/terraform/continuidad.tf`): los dos contenedores con su política por tiempo y el rol *Storage Blob Data Contributor* de la identidad del API solo sobre ellos; `EVIDENCE_ACCOUNT` en el API. Mientras la política no esté bloqueada se puede quitar (y destruir un entorno de prueba); `evidence_lock = true` la bloquea, y eso es **irreversible**: nadie la acorta ni la quita, y la cuenta no se puede borrar mientras haya evidencia vigente. Sin `EVIDENCE_ACCOUNT` (desarrollo), los archivos van a `DATA_DIR/evidencia` y el panel avisa que no son inmutables. Si un contenedor perdió su política, el panel también lo avisa.

## Estados de un servicio

| Estado | Significa | Cuándo cambia |
|---|---|---|
| Sin BIA | El servicio no tiene objetivos cargados | Al cargar o importar su BIA |
| Documentado, no probado | Tiene objetivos, pero nada los demuestra | Con su primera prueba de restauración exitosa (10.4) |
| Probado con evidencia | Una prueba reciente alcanzó su RTO y RPO | — |

La columna *Última prueba* se llena con las pruebas de restauración (10.4).
