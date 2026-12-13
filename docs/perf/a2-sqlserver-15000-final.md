# A0 · Línea base de escala

Generado por `python -m perf.medir` el 2026-12-03. Escalas: 15000 recursos. Carga: 10 usuarios concurrentes, 20 peticiones por endpoint. Un proceso uvicorn, como en producción. Motor: SQL Server.

> Disco local en lugar de Azure Files y base local: comparan escalas y cambios; en Azure los tiempos absolutos serán mayores.

## Recolección (procesamiento propio, sin la latencia de Azure)

| Paso | 15000 recursos |
|---|---|
| inventory | 4.91 s |
| classification | 3.89 s |
| costs | 55.07 s |
| findings | 37.64 s |
| readmodel | 9.53 s |
| Filas de costo (30 días) | 316,230 |
| Hallazgos | 2,712 |
| Base de datos | SQL Server |
| Vista más grande en caché (JSON) | 10408 KB |

## Memoria del API

| Momento | 15000 |
|---|---|
| Al arrancar | 98.9 MB |
| Tras la primera visita | 204.9 MB |
| Tras la carga | 321.6 MB |

## Alcance de un equipo (en el proceso, por petición)

| Operación | 15000 |
|---|---|
| uids_visibles | 23 ms |
| recursos_equipo | 7 ms |
| hallazgos_equipo | 15 ms |

## En frío: primera visita tras la recolección (ms)

| Endpoint | 15000 |
|---|---|
| `/api/inicio/pendientes` | 881 |
| `/api/inicio/cambios` | 300 |
| `/api/activos/recursos` | 2761 |
| `/api/activos/recursos?q=prod03` | 94 |
| `/api/activos/recursos?pagina=40` | 24 |
| `/api/activos/servicios` | 1418 |
| `/api/findings` | 1814 |
| `/api/incidents` | 44 |
| `/api/incidents/stats` | 227 |
| `/api/compliance` | 149 |
| `/api/compliance/assets` | 2968 |
| `/api/inventory/report` | 8 |
| `/api/history/costs` | 580 |
| `/api/accounts` | 138 |
| `/api/costos/alertas` | 20 |
| `/api/inicio/valor` | 183 |

## Con carga: p50 / p95 / p99 en ms (10 concurrentes)

| Endpoint | 15000 | KB |
|---|---|---|
| `/api/inicio/pendientes` | 756 / 1029 / 1036 | 17.0 |
| `/api/inicio/cambios` | 290 / 314 / 361 | 0.7 |
| `/api/activos/recursos` | 237 / 269 / 296 | 31.1 |
| `/api/activos/recursos?q=prod03` | 202 / 252 / 255 | 30.4 |
| `/api/activos/recursos?pagina=40` | 255 / 359 / 393 | 29.5 |
| `/api/activos/servicios` | 128 / 130 / 132 | 87.9 |
| `/api/findings` | 138 / 227 / 228 | 96.8 |
| `/api/incidents` | 895 / 1014 / 1016 | 62.0 |
| `/api/incidents/stats` | 1202 / 1285 / 1327 | 0.2 |
| `/api/compliance` | 41 / 55 / 59 | 25.9 |
| `/api/compliance/assets` | 1598 / 1611 / 1612 | 34.4 |
| `/api/inventory/report` | 42 / 81 / 84 | 13.4 |
| `/api/history/costs` | 36 / 43 / 52 | 10.7 |
| `/api/accounts` | 27 / 46 / 46 | 4.8 |
| `/api/costos/alertas` | 90 / 111 / 130 | 0.0 |
| `/api/inicio/valor` | 1839 / 2068 / 2143 | 1.9 |
