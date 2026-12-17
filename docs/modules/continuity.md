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

## Estados de un servicio

| Estado | Significa | Cuándo cambia |
|---|---|---|
| Sin BIA | El servicio no tiene objetivos cargados | Al cargar o importar su BIA |
| Documentado, no probado | Tiene objetivos, pero nada los demuestra | Con su primera prueba de restauración exitosa (10.4) |
| Probado con evidencia | Una prueba reciente alcanzó su RTO y RPO | — |

Las columnas *Respaldo* y *Última prueba* se llenan con la postura de respaldo (10.2) y las pruebas (10.4).
