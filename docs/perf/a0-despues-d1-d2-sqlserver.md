# A0 · Línea base de escala

Generado por `python -m perf.medir` el 2026-12-02. Escalas: 5000, 15000 recursos. Carga: 10 usuarios concurrentes, 20 peticiones por endpoint. Un proceso uvicorn, como en producción. Motor: SQL Server.

> Disco local en lugar de Azure Files y base local: comparan escalas y cambios; en Azure los tiempos absolutos serán mayores.

## Recolección (procesamiento propio, sin la latencia de Azure)

| Paso | 5000 recursos | 15000 recursos |
|---|---|---|
| inventory | 14.38 s | 35.21 s |
| classification | 11.75 s | 29.24 s |
| costs | 152.01 s | 448.17 s |
| findings | 11.15 s | 33.85 s |
| readmodel | 4.55 s | 8.16 s |
| Filas de costo (30 días) | 104,670 | 316,230 |
| Hallazgos | 829 | 2,712 |
| Base de datos | SQL Server | SQL Server |
| Vista más grande en caché (JSON) | 3469 KB | 10408 KB |

## Memoria del API

| Momento | 5000 | 15000 |
|---|---|---|
| Al arrancar | 98.5 MB | 98.6 MB |
| Tras la primera visita | 150.4 MB | 214.4 MB |
| Tras la carga | 245.2 MB | 421.4 MB |

## Alcance de un equipo (en el proceso, por petición)

| Operación | 5000 | 15000 |
|---|---|---|
| uids_visibles | 33 ms | 107 ms |
| recursos_equipo | 30 ms | 113 ms |
| hallazgos_equipo | 41 ms | 152 ms |

## En frío: primera visita tras la recolección (ms)

| Endpoint | 5000 | 15000 |
|---|---|---|
| `/api/inicio/pendientes` | 476 | 597 |
| `/api/inicio/cambios` | 150 | 206 |
| `/api/activos/recursos` | 1136 | 2614 |
| `/api/activos/recursos?q=prod03` | 47 | 111 |
| `/api/activos/recursos?pagina=40` | 52 | 118 |
| `/api/activos/servicios` | 697 | 1373 |
| `/api/findings` | 366 | 2082 |
| `/api/incidents` | 31 | 42 |
| `/api/incidents/stats` | 26 | 33 |
| `/api/compliance` | 106 | 132 |
| `/api/compliance/assets` | 995 | 3333 |
| `/api/inventory/report` | 240 | 808 |
| `/api/history/costs` | 685 | 505 |
| `/api/accounts` | 183 | 122 |
| `/api/costos/alertas` | 24 | 19 |
| `/api/inicio/valor` | 135 | 173 |

## Con carga: p50 / p95 / p99 en ms (10 concurrentes)

| Endpoint | 5000 | 15000 | KB |
|---|---|---|---|
| `/api/inicio/pendientes` | 603 / 731 / 753 | 721 / 883 / 912 | 17.0 |
| `/api/inicio/cambios` | 240 / 332 / 335 | 297 / 373 / 373 | 0.7 |
| `/api/activos/recursos` | 438 / 462 / 463 | 1531 / 1857 / 1865 | 31.1 |
| `/api/activos/recursos?q=prod03` | 406 / 498 / 605 | 1054 / 1118 / 1119 | 30.4 |
| `/api/activos/recursos?pagina=40` | 444 / 458 / 551 | 1163 / 1175 / 1313 | 29.5 |
| `/api/activos/servicios` | 1310 / 1377 / 1377 | 3695 / 3748 / 3753 | 87.9 |
| `/api/findings` | 968 / 1039 / 1042 | 3385 / 3699 / 3981 | 2599.6 |
| `/api/incidents` | 490 / 534 / 571 | 824 / 1026 / 1026 | 62.0 |
| `/api/incidents/stats` | 444 / 519 / 544 | 1352 / 1480 / 1481 | 0.2 |
| `/api/compliance` | 50 / 71 / 72 | 48 / 74 / 77 | 25.9 |
| `/api/compliance/assets` | 3034 / 3289 / 3291 | 8459 / 10083 / 11268 | 9816.7 |
| `/api/inventory/report` | 2298 / 2686 / 2692 | 6507 / 7254 / 9186 | 8899.4 |
| `/api/history/costs` | 39 / 56 / 73 | 67 / 88 / 91 | 10.7 |
| `/api/accounts` | 27 / 46 / 47 | 37 / 58 / 58 | 4.8 |
| `/api/costos/alertas` | 73 / 101 / 101 | 83 / 130 / 131 | 0.0 |
| `/api/inicio/valor` | 628 / 873 / 875 | 1859 / 2078 / 2216 | 1.9 |
