# A0 · Línea base de escala

Generado por `python -m perf.medir` el 2026-12-03. Escalas: 5000, 15000 recursos. Carga: 10 usuarios concurrentes, 20 peticiones por endpoint. Un proceso uvicorn, como en producción. Motor: SQL Server.

> Disco local en lugar de Azure Files y base local: comparan escalas y cambios; en Azure los tiempos absolutos serán mayores.

## Recolección (procesamiento propio, sin la latencia de Azure)

| Paso | 5000 recursos | 15000 recursos |
|---|---|---|
| inventory | 3.74 s | 4.56 s |
| classification | 1.25 s | 4.09 s |
| costs | 50.22 s | 63.38 s |
| findings | 11.57 s | 35.25 s |
| readmodel | 4.91 s | 9.55 s |
| Filas de costo (30 días) | 104,670 | 316,230 |
| Hallazgos | 829 | 2,712 |
| Base de datos | SQL Server | SQL Server |
| Vista más grande en caché (JSON) | 3469 KB | 10408 KB |

## Memoria del API

| Momento | 5000 | 15000 |
|---|---|---|
| Al arrancar | 98.8 MB | 98.9 MB |
| Tras la primera visita | 153.7 MB | 205.8 MB |
| Tras la carga | 218.1 MB | 338.6 MB |

## Alcance de un equipo (en el proceso, por petición)

| Operación | 5000 | 15000 |
|---|---|---|
| uids_visibles | 7 ms | 27 ms |
| recursos_equipo | 2 ms | 9 ms |
| hallazgos_equipo | 4 ms | 24 ms |

## En frío: primera visita tras la recolección (ms)

| Endpoint | 5000 | 15000 |
|---|---|---|
| `/api/inicio/pendientes` | 516 | 638 |
| `/api/inicio/cambios` | 211 | 235 |
| `/api/activos/recursos` | 1251 | 2918 |
| `/api/activos/recursos?q=prod03` | 49 | 115 |
| `/api/activos/recursos?pagina=40` | 14 | 26 |
| `/api/activos/servicios` | 727 | 1382 |
| `/api/findings` | 336 | 1784 |
| `/api/incidents` | 33 | 42 |
| `/api/incidents/stats` | 25 | 250 |
| `/api/compliance` | 97 | 130 |
| `/api/compliance/assets` | 805 | 2546 |
| `/api/inventory/report` | 6 | 8 |
| `/api/history/costs` | 683 | 583 |
| `/api/accounts` | 203 | 150 |
| `/api/costos/alertas` | 22 | 20 |
| `/api/inicio/valor` | 128 | 183 |

## Con carga: p50 / p95 / p99 en ms (10 concurrentes)

| Endpoint | 5000 | 15000 | KB |
|---|---|---|---|
| `/api/inicio/pendientes` | 520 / 670 / 672 | 763 / 1120 / 1120 | 17.0 |
| `/api/inicio/cambios` | 275 / 301 / 310 | 310 / 381 / 405 | 0.7 |
| `/api/activos/recursos` | 174 / 244 / 246 | 286 / 306 / 422 | 31.1 |
| `/api/activos/recursos?q=prod03` | 80 / 96 / 103 | 207 / 253 / 300 | 30.4 |
| `/api/activos/recursos?pagina=40` | 91 / 98 / 100 | 242 / 285 / 287 | 29.5 |
| `/api/activos/servicios` | 1365 / 1401 / 1497 | 3201 / 3578 / 3771 | 87.9 |
| `/api/findings` | 134 / 163 / 166 | 129 / 201 / 202 | 96.8 |
| `/api/incidents` | 492 / 540 / 598 | 918 / 1007 / 1022 | 62.0 |
| `/api/incidents/stats` | 477 / 553 / 571 | 1155 / 1233 / 1251 | 0.2 |
| `/api/compliance` | 39 / 46 / 46 | 40 / 52 / 52 | 25.9 |
| `/api/compliance/assets` | 193 / 216 / 218 | 2073 / 2094 / 2095 | 34.4 |
| `/api/inventory/report` | 29 / 45 / 46 | 43 / 62 / 63 | 13.4 |
| `/api/history/costs` | 29 / 43 / 46 | 36 / 48 / 49 | 10.7 |
| `/api/accounts` | 24 / 38 / 39 | 27 / 47 / 49 | 4.8 |
| `/api/costos/alertas` | 70 / 98 / 101 | 77 / 100 / 126 | 0.0 |
| `/api/inicio/valor` | 703 / 828 / 912 | 1837 / 2029 / 2061 | 1.9 |
