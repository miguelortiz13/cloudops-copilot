"""
Prueba de carga del API (plan 15, etapa A0): N usuarios concurrentes repiten cada endpoint y se mide p50, p95 y p99.

    python -m perf.carga --url http://127.0.0.1:8765 --concurrencia 10 --repeticiones 100
"""

import argparse
import asyncio
import statistics
import time
from typing import Dict, List

import httpx

# Lo que abre el panel a diario, de más a menos visitado. Ninguno llama a la nube en vivo.
ENDPOINTS = [
    "/api/inicio/pendientes", "/api/inicio/cambios", "/api/activos/recursos", "/api/activos/recursos?q=prod03",
    "/api/activos/recursos?pagina=40", "/api/activos/servicios", "/api/findings", "/api/incidents", "/api/incidents/stats",
    "/api/compliance", "/api/compliance/assets", "/api/inventory/report", "/api/history/costs", "/api/accounts",
    "/api/costos/alertas", "/api/inicio/valor",
]


TIEMPO_MAXIMO = 60  # segundos: más que esto, la página ya está rota para quien la abre


def percentil(valores: List[float], p: float) -> float:
    if not valores:
        return 0.0
    orden = sorted(valores)
    return orden[min(len(orden) - 1, int(round(p / 100 * (len(orden) - 1))))]


async def medir(cliente: httpx.AsyncClient, ruta: str, concurrencia: int, repeticiones: int) -> Dict:
    tiempos: List[float] = []
    codigos: Dict[int, int] = {}
    tam = 0
    sem = asyncio.Semaphore(concurrencia)

    async def una():
        nonlocal tam
        async with sem:
            t = time.perf_counter()
            try:
                r = await cliente.get(ruta)
                codigo, tam = r.status_code, len(r.content)
            except httpx.TimeoutException:
                codigo = "timeout"  # cuenta como respuesta del tiempo máximo: es lo que ve quien espera
            tiempos.append((time.perf_counter() - t) * 1000)
            codigos[codigo] = codigos.get(codigo, 0) + 1

    t0 = time.perf_counter()
    await asyncio.gather(*(una() for _ in range(repeticiones)))
    total = time.perf_counter() - t0
    return {"ruta": ruta, "codigos": codigos, "kb": round(tam / 1024, 1), "p50": round(percentil(tiempos, 50)),
            "p95": round(percentil(tiempos, 95)), "p99": round(percentil(tiempos, 99)), "media": round(statistics.mean(tiempos)),
            "rps": round(repeticiones / total, 1)}


async def frio(url: str) -> List[Dict]:
    """Una petición por endpoint con la caché vacía: lo que ve el primero que entra después de la recolección."""
    salida = []
    async with httpx.AsyncClient(base_url=url, timeout=TIEMPO_MAXIMO) as c:
        for ruta in ENDPOINTS:
            t = time.perf_counter()
            try:
                codigo = (await c.get(ruta)).status_code
            except httpx.TimeoutException:
                codigo = "timeout"
            salida.append({"ruta": ruta, "codigo": codigo, "ms": round((time.perf_counter() - t) * 1000)})
    return salida


async def caliente(url: str, concurrencia: int, repeticiones: int) -> List[Dict]:
    async with httpx.AsyncClient(base_url=url, timeout=TIEMPO_MAXIMO, limits=httpx.Limits(max_connections=concurrencia)) as c:
        return [await medir(c, ruta, concurrencia, repeticiones) for ruta in ENDPOINTS]


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--url", default="http://127.0.0.1:8765")
    a.add_argument("--concurrencia", type=int, default=10)
    a.add_argument("--repeticiones", type=int, default=100)
    args = a.parse_args()
    for fila in asyncio.run(caliente(args.url, args.concurrencia, args.repeticiones)):
        print(fila)
