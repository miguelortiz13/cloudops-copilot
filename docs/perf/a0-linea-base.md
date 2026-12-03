# A0 · Línea base de escala

Generado por `python -m perf.medir` el 2026-12-02. Escalas: 5000, 15000 recursos. Carga: 10 usuarios concurrentes, 20 peticiones por endpoint. Un proceso uvicorn, como en producción.

> SQLite y disco local: comparan escalas y cambios; en Azure SQL y Azure Files los tiempos absolutos serán mayores.

## Recolección (procesamiento propio, sin la latencia de Azure)

| Paso | 5000 recursos | 15000 recursos |
|---|---|---|
| inventory | 0.71 s | 2.07 s |
| classification | 0.75 s | 2.12 s |
| costs | 16.16 s | 52.45 s |
| findings | 0.73 s | 1.58 s |
| readmodel | 6.97 s | 19.98 s |
| Filas de costo (30 días) | 104,670 | 316,230 |
| Hallazgos | 829 | 2,712 |
| Base de datos | 68.6 MB | 207.6 MB |
| Vista más grande en caché (JSON) | 3469 KB | 10408 KB |

## Memoria del API

| Momento | 5000 | 15000 |
|---|---|---|
| Al arrancar | 98.6 MB | 98.7 MB |
| Tras la primera visita | 138.1 MB | 184.9 MB |
| Tras la carga | 391.7 MB | 688.2 MB |

## Alcance de un equipo (en el proceso, por petición)

| Operación | 5000 | 15000 |
|---|---|---|
| uids_visibles | 37 ms | 96 ms |
| recursos_equipo | 33 ms | 95 ms |
| hallazgos_equipo | 49 ms | 123 ms |

## En frío: primera visita tras la recolección (ms)

| Endpoint | 5000 | 15000 |
|---|---|---|
| `/api/inicio/pendientes` | 222 | 225 |
| `/api/inicio/cambios` | 42 | 55 |
| `/api/activos/recursos` | 1292 | 3631 |
| `/api/activos/recursos?q=prod03` | 45 | 123 |
| `/api/activos/recursos?pagina=40` | 54 | 113 |
| `/api/activos/servicios` | 1494 | 5303 |
| `/api/findings` | 155 | 711 |
| `/api/incidents` | 17 | 33 |
| `/api/incidents/stats` | 11 | 14 |
| `/api/compliance` | 46 | 74 |
| `/api/compliance/assets` | 947 | 2868 |
| `/api/inventory/report` | 323 | 693 |
| `/api/history/costs` | 2265 | 7191 |
| `/api/accounts` | 152 | 454 |
| `/api/costos/alertas` | 12 | 10 |
| `/api/inicio/valor` | 38 | 69 |

## Con carga: p50 / p95 / p99 en ms (10 concurrentes)

| Endpoint | 5000 | 15000 | KB |
|---|---|---|---|
| `/api/inicio/pendientes` | 18212 / 18805 / 18867 | 57992 / 59957 / 59977 | 16.5 |
| `/api/inicio/cambios` | 239 / 297 / 301 | 271 / 439 / 453 | 0.7 |
| `/api/activos/recursos` | 485 / 506 / 515 | 1575 / 1694 / 1699 | 31.1 |
| `/api/activos/recursos?q=prod03` | 413 / 442 / 458 | 1150 / 1192 / 1194 | 30.4 |
| `/api/activos/recursos?pagina=40` | 561 / 665 / 668 | 1100 / 1444 / 1445 | 29.5 |
| `/api/activos/servicios` | 60065 / 60067 / 60068 {'timeout': 15, 500: 5} | 60065 / 60069 / 60070 {'timeout': 15, 500: 5} | 0.0 |
| `/api/findings` | 1544 / 1576 / 1745 | 4539 / 4838 / 5061 | 2567.8 |
| `/api/incidents` | 16144 / 28352 / 29155 | 60041 / 60048 / 60049 {500: 2, 'timeout': 18} | 0.0 |
| `/api/incidents/stats` | 3508 / 3736 / 3738 | 60083 / 60090 / 60091 {'timeout': 20} | 0.0 |
| `/api/compliance` | 79 / 119 / 149 | 60079 / 60082 / 60083 {'timeout': 20} | 0.0 |
| `/api/compliance/assets` | 3667 / 3977 / 4010 | 60088 / 60092 / 60093 {'timeout': 20} | 0.0 |
| `/api/inventory/report` | 4445 / 5370 / 5370 | 60083 / 60084 / 60085 {'timeout': 20} | 0.0 |
| `/api/history/costs` | 814 / 861 / 862 | 60212 / 60215 / 60217 {'timeout': 20} | 0.0 |
| `/api/accounts` | 268 / 280 / 334 | 60092 / 60094 / 60095 {'timeout': 20} | 0.0 |
| `/api/costos/alertas` | 302 / 610 / 657 | 60088 / 60092 / 60093 {'timeout': 20} | 0.0 |
| `/api/inicio/valor` | 4031 / 5108 / 5171 | 60152 / 60155 / 60156 {'timeout': 20} | 0.0 |
