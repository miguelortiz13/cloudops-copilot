"""
Línea base de la etapa A0 (plan 15): por cada escala, genera los datos, corre los recolectores, levanta el API real
(uvicorn, un proceso como en producción) y mide latencias en frío y con carga, la memoria del proceso y el costo del
alcance por equipo. Escribe un informe en Markdown.

    python -m perf.medir --escalas 5000,15000 --salida ../docs/perf/a0-linea-base.md

Con `--sqlserver` cada escala usa una base nueva en un SQL Server (p. ej. el contenedor de Docker del README de
perf), el mismo motor que Azure SQL; sin él, SQLite, que con varios hilos se degrada por sí solo y exagera la
concurrencia. La contraseña va en la variable A0_SQL_PASSWORD, nunca en la línea de comandos.

Limitaciones: disco local en lugar de Azure Files (DATA_DIR) y sin autenticación (el token de Entra ID se valida igual
en producción). Los números sirven para comparar escalas y cambios, no como valor absoluto de producción.
"""

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Dict, List

RAIZ = Path(__file__).resolve().parents[1]


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _rss_mb(pid: int) -> float:
    for linea in Path(f"/proc/{pid}/status").read_text().splitlines():
        if linea.startswith("VmRSS:"):
            return round(int(linea.split()[1]) / 1024, 1)
    return 0.0


def _alcance_en_proceso() -> Dict[str, float]:
    """Lo que paga cada petición de un equipo: filtrar todo el inventario por su alcance (hoy en Python)."""
    from app.core.acceso import Alcance
    from app.dominios.activos import servicio
    from app.readmodel import service

    alcance = Alcance(projects=frozenset({"prod03"}))
    salida = {}
    for nombre, f in (("uids_visibles", lambda: service.uids_visibles(alcance)),
                      ("recursos_equipo", lambda: servicio.recursos(alcance=alcance)),
                      ("hallazgos_equipo", lambda: service.hallazgos_de(alcance))):
        t = time.perf_counter()
        for _ in range(5):
            f()
        salida[nombre] = round((time.perf_counter() - t) / 5 * 1000)
    return salida


def _sqlserver(servidor: str, nombre: str, crear: bool) -> str:
    """Crea (o borra) una base vacía en el servidor y devuelve su URL."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(servidor).set(password=os.environ["A0_SQL_PASSWORD"],
                                 query={"Encrypt": "yes", "TrustServerCertificate": "yes"})
    maestro = create_engine(url.set(database="master"), isolation_level="AUTOCOMMIT")
    with maestro.connect() as c:
        c.execute(text(f"IF DB_ID('{nombre}') IS NOT NULL BEGIN ALTER DATABASE [{nombre}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                       f"DROP DATABASE [{nombre}] END"))
        if crear:
            c.execute(text(f"CREATE DATABASE [{nombre}]"))
    maestro.dispose()
    return url.set(database=nombre).render_as_string(hide_password=False)


def una_escala(recursos: int, suscripciones: int, concurrencia: int, repeticiones: int, servidor: str = "") -> Dict:
    from perf import carga, sintetico

    trabajo = Path(tempfile.mkdtemp(prefix=f"a0-{recursos}-"))
    base, datos = trabajo / "base.db", trabajo / "datos"
    datos.mkdir()
    url = _sqlserver(servidor, f"a0_{recursos}", True) if servidor else str(base)
    sintetico._entorno(url, str(datos))
    resultado: Dict = {"recursos": recursos, "suscripciones": suscripciones}
    resultado["recoleccion"] = sintetico.poblar(recursos, suscripciones)
    cache = datos / "readmodel"
    resultado["cache_kb"] = {p.name[:8]: round(p.stat().st_size / 1024) for p in sorted(cache.glob("*.json"), key=lambda p: -p.stat().st_size)[:3]}
    resultado["alcance_ms"] = _alcance_en_proceso()
    resultado["base_mb"] = round(base.stat().st_size / 1024 / 1024, 1) if not servidor else None
    resultado["motor"] = "SQL Server" if servidor else "SQLite"

    puerto = _puerto()
    url = f"http://127.0.0.1:{puerto}"
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(puerto), "--log-level", "warning"],
                            cwd=RAIZ, env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{url}/openapi.json", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        resultado["rss_arranque_mb"] = _rss_mb(proc.pid)
        shutil.rmtree(cache, ignore_errors=True)  # en frío: la primera visita después de la recolección
        resultado["frio"] = asyncio.run(carga.frio(url))
        resultado["rss_frio_mb"] = _rss_mb(proc.pid)
        resultado["caliente"] = asyncio.run(carga.caliente(url, concurrencia, repeticiones))
        resultado["rss_carga_mb"] = _rss_mb(proc.pid)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:  # sigue procesando peticiones que el cliente ya abandonó
            proc.kill()
            proc.wait()
        shutil.rmtree(trabajo, ignore_errors=True)
        from app.db import engine as db

        db.reset_engine()
        if servidor:
            _sqlserver(servidor, f"a0_{recursos}", False)
    return resultado


def informe(resultados: List[Dict], concurrencia: int, repeticiones: int) -> str:
    esc = [r["recursos"] for r in resultados]
    l = ["# A0 · Línea base de escala", "",
         f"Generado por `python -m perf.medir` el {time.strftime('%Y-%m-%d')}. Escalas: {', '.join(map(str, esc))} recursos. "
         f"Carga: {concurrencia} usuarios concurrentes, {repeticiones} peticiones por endpoint. Un proceso uvicorn, como en producción. "
         f"Motor: {resultados[0].get('motor', 'SQLite')}.",
         "", "> Disco local en lugar de Azure Files y base local: comparan escalas y cambios; en Azure los tiempos absolutos serán mayores.", "",
         "## Recolección (procesamiento propio, sin la latencia de Azure)", "",
         "| Paso | " + " | ".join(f"{e} recursos" for e in esc) + " |", "|---|" + "---|" * len(esc)]
    for paso in ("inventory", "classification", "costs", "findings", "readmodel"):
        l.append(f"| {paso} | " + " | ".join(f"{r['recoleccion'][paso]} s" for r in resultados) + " |")
    for k, t in (("filas_costo", "Filas de costo (30 días)"), ("hallazgos", "Hallazgos")):
        l.append(f"| {t} | " + " | ".join(f"{r['recoleccion'][k]:,}" for r in resultados) + " |")
    l.append("| Base de datos | " + " | ".join(f"{r['base_mb']} MB" if r.get("base_mb") else r.get("motor", "") for r in resultados) + " |")
    l.append("| Vista más grande en caché (JSON) | " + " | ".join(f"{max(r['cache_kb'].values())} KB" for r in resultados) + " |")
    l += ["", "## Memoria del API", "", "| Momento | " + " | ".join(f"{e}" for e in esc) + " |", "|---|" + "---|" * len(esc)]
    for k, t in (("rss_arranque_mb", "Al arrancar"), ("rss_frio_mb", "Tras la primera visita"), ("rss_carga_mb", "Tras la carga")):
        l.append(f"| {t} | " + " | ".join(f"{r[k]} MB" for r in resultados) + " |")
    l += ["", "## Alcance de un equipo (en el proceso, por petición)", "", "| Operación | " + " | ".join(map(str, esc)) + " |",
          "|---|" + "---|" * len(esc)]
    for k in resultados[0]["alcance_ms"]:
        l.append(f"| {k} | " + " | ".join(f"{r['alcance_ms'][k]} ms" for r in resultados) + " |")
    l += ["", "## En frío: primera visita tras la recolección (ms)", "", "| Endpoint | " + " | ".join(map(str, esc)) + " |",
          "|---|" + "---|" * len(esc)]
    for i, f in enumerate(resultados[0]["frio"]):
        l.append(f"| `{f['ruta']}` | " + " | ".join(
            f"{r['frio'][i]['ms']}" + ("" if r['frio'][i]['codigo'] == 200 else f" ({r['frio'][i]['codigo']})") for r in resultados) + " |")
    l += ["", f"## Con carga: p50 / p95 / p99 en ms ({concurrencia} concurrentes)", "",
          "| Endpoint | " + " | ".join(f"{e}" for e in esc) + " | KB |", "|---|" + "---|" * len(esc) + "---|"]
    for i, f in enumerate(resultados[0]["caliente"]):
        celdas = []
        for r in resultados:
            c = r["caliente"][i]
            error = "" if set(c["codigos"]) == {200} else f" {c['codigos']}"
            celdas.append(f"{c['p50']} / {c['p95']} / {c['p99']}{error}")
        l.append(f"| `{f['ruta']}` | " + " | ".join(celdas) + f" | {resultados[-1]['caliente'][i]['kb']} |")
    return "\n".join(l) + "\n"


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--escalas", default="5000,15000")
    a.add_argument("--suscripciones", type=int, default=30)
    a.add_argument("--concurrencia", type=int, default=10)
    a.add_argument("--repeticiones", type=int, default=100)
    a.add_argument("--salida", default="")
    a.add_argument("--json", default="")
    a.add_argument("--sqlserver", default="", help="mssql+mssqlpython://sa@127.0.0.1:14330 (contraseña en A0_SQL_PASSWORD)")
    args = a.parse_args()
    resultados = []
    for e in args.escalas.split(","):
        resultados.append(una_escala(int(e), args.suscripciones, args.concurrencia, args.repeticiones, args.sqlserver))
        if args.json:  # después de cada escala: una falla en la siguiente no pierde lo medido
            Path(args.json).write_text(json.dumps(resultados, indent=1, default=str))
    texto = informe(resultados, args.concurrencia, args.repeticiones)
    if args.salida:
        Path(args.salida).parent.mkdir(parents=True, exist_ok=True)
        Path(args.salida).write_text(texto)
    print(texto)
