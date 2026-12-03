# A0 · Línea base de escala

Generado por `python -m perf.medir` el 2026-12-02. Escalas: 5000, 15000 recursos. Carga: 10 usuarios concurrentes, 20 peticiones por endpoint. Un proceso uvicorn, como en producción. Motor: SQL Server.

> Disco local en lugar de Azure Files y base local: comparan escalas y cambios; en Azure los tiempos absolutos serán mayores.

## Recolección (procesamiento propio, sin la latencia de Azure)

| Paso | 5000 recursos | 15000 recursos |
|---|---|---|
| inventory | 15.03 s | 36.29 s |
| classification | 12.15 s | 28.35 s |
| costs | 157.99 s | 435.17 s |
| findings | 12.79 s | 35.44 s |
| readmodel | 5.41 s | 7.89 s |
| Filas de costo (30 días) | 104,670 | 316,230 |
| Hallazgos | 829 | 2,712 |
| Base de datos | SQL Server | SQL Server |
| Vista más grande en caché (JSON) | 3469 KB | 10408 KB |

## Memoria del API

| Momento | 5000 | 15000 |
|---|---|---|
| Al arrancar | 98.8 MB | 98.6 MB |
| Tras la primera visita | 144.0 MB | 190.0 MB |
| Tras la carga | 298.8 MB | 576.2 MB |

## Alcance de un equipo (en el proceso, por petición)

| Operación | 5000 | 15000 |
|---|---|---|
| uids_visibles | 40 ms | 105 ms |
| recursos_equipo | 38 ms | 105 ms |
| hallazgos_equipo | 47 ms | 131 ms |

## En frío: primera visita tras la recolección (ms)

| Endpoint | 5000 | 15000 |
|---|---|---|
| `/api/inicio/pendientes` | 560 | 755 |
| `/api/inicio/cambios` | 169 | 233 |
| `/api/activos/recursos` | 1319 | 2639 |
| `/api/activos/recursos?q=prod03` | 90 | 123 |
| `/api/activos/recursos?pagina=40` | 69 | 124 |
| `/api/activos/servicios` | 1828 | 3783 |
| `/api/findings` | 540 | 1977 |
| `/api/incidents` | 52 | 39 |
| `/api/incidents/stats` | 36 | 35 |
| `/api/compliance` | 153 | 129 |
| `/api/compliance/assets` | 1216 | 3090 |
| `/api/inventory/report` | 354 | 708 |
| `/api/history/costs` | 904 | 566 |
| `/api/accounts` | 268 | 140 |
| `/api/costos/alertas` | 32 | 18 |
| `/api/inicio/valor` | 186 | 167 |

## Con carga: p50 / p95 / p99 en ms (10 concurrentes)

| Endpoint | 5000 | 15000 | KB |
|---|---|---|---|
| `/api/inicio/pendientes` | 5033 / 5361 / 5376 | 14905 / 15928 / 16105 | 17.0 |
| `/api/inicio/cambios` | 438 / 524 / 524 | 306 / 477 / 488 | 0.7 |
| `/api/activos/recursos` | 477 / 502 / 675 | 1918 / 1987 / 1990 | 31.1 |
| `/api/activos/recursos?q=prod03` | 481 / 613 / 618 | 914 / 1320 / 1336 | 30.4 |
| `/api/activos/recursos?pagina=40` | 533 / 542 / 542 | 1258 / 1307 / 1310 | 29.5 |
| `/api/activos/servicios` | 29680 / 32096 / 32223 | 60061 / 60091 / 60092 {'timeout': 20} | 0.0 |
| `/api/findings` | 1090 / 1239 / 1243 | 5366 / 6138 / 6262 | 2599.6 |
| `/api/incidents` | 447 / 593 / 626 | 3035 / 7394 / 7498 | 62.0 |
| `/api/incidents/stats` | 464 / 551 / 553 | 27596 / 36758 / 38867 | 0.2 |
| `/api/compliance` | 73 / 97 / 98 | 171 / 188 / 189 | 25.9 |
| `/api/compliance/assets` | 3241 / 3653 / 3693 | 8986 / 9141 / 9181 | 9816.7 |
| `/api/inventory/report` | 2661 / 3161 / 3164 | 6911 / 7515 / 7543 | 8899.4 |
| `/api/history/costs` | 46 / 61 / 70 | 66 / 80 / 82 | 10.7 |
| `/api/accounts` | 42 / 77 / 79 | 31 / 51 / 57 | 4.8 |
| `/api/costos/alertas` | 95 / 115 / 142 | 80 / 175 / 175 | 0.0 |
| `/api/inicio/valor` | 790 / 837 / 871 | 1652 / 1764 / 2049 | 1.9 |
