"""
Aceptación de la etapa A1 (plan 15): tres réplicas del API (procesos uvicorn) sobre la misma base y el mismo DATA_DIR se
comportan como una. Por HTTP, contra el servidor MCP:

1. un token emitido sirve en cualquier réplica;
2. el cupo por token se cuenta entre todas (MCP_MAX_POR_HORA=5: la sexta llamada, en la réplica que sea, se rechaza);
3. un token revocado deja de servir en todas al instante.

    A0_SQL_PASSWORD=... python -m perf.replicas --sqlserver mssql+mssqlpython://sa@127.0.0.1:14330
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx

from perf.medir import RAIZ, _puerto, _sqlserver

CUPO = 5


def _rpc(url: str, token: str, metodo: str, **params) -> httpx.Response:
    return httpx.post(f"{url}/mcp", headers={"Authorization": f"Bearer {token}"}, timeout=30,
                      json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params})


def main(servidor: str) -> int:
    from perf import sintetico

    datos = Path(tempfile.mkdtemp(prefix="a1-"))
    url_base = _sqlserver(servidor, "a1_replicas", True) if servidor else str(datos / "base.db")
    sintetico._entorno(url_base, str(datos))
    os.environ.update({"AUTH_ENABLED": "true", "MCP_MAX_POR_HORA": str(CUPO)})
    from app.db import engine as db
    from app.db.models import Base
    from app.dominios.plataforma import mcp

    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    token = mcp.emitir("a1", 1, "prueba@a1")

    replicas, procesos = [], []
    for n in range(3):
        puerto = _puerto()
        entorno = {**os.environ, "CLOUDOPS_ESCRITOR": f"api-{n}"}
        procesos.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(puerto), "--log-level", "warning"],
                                         cwd=RAIZ, env=entorno, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        replicas.append(f"http://127.0.0.1:{puerto}")
    fallas = []
    try:
        for url in replicas:
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"{url}/openapi.json", timeout=2)
                    break
                except OSError:
                    time.sleep(0.5)
        # 1. El token sirve en las tres.
        codigos = [_rpc(url, token["token"], "tools/list").status_code for url in replicas]
        if codigos != [200, 200, 200]:
            fallas.append(f"tools/list por réplica: {codigos}")
        # 2. Cupo compartido: 6 llamadas repartidas; solo la última se rechaza.
        cupo = []
        for i in range(CUPO + 1):
            r = _rpc(replicas[i % 3], token["token"], "tools/call", name="hallazgos", arguments={}).json()["result"]
            cupo.append("Cupo agotado" in r["content"][0]["text"])
        if cupo != [False] * CUPO + [True]:
            fallas.append(f"cupo entre réplicas (True = rechazada): {cupo}")
        # 3. Revocado (desde cualquier lado: la base es una): ninguna lo acepta.
        mcp.revocar(token["id"], "prueba@a1")
        codigos = [_rpc(url, token["token"], "ping").status_code for url in replicas]
        if codigos != [401, 401, 401]:
            fallas.append(f"ping con token revocado: {codigos}")
    finally:
        for p in procesos:
            p.terminate()
        for p in procesos:
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
        db.reset_engine()
        if servidor:
            _sqlserver(servidor, "a1_replicas", False)
    print("A1 OK: tres réplicas, un solo estado." if not fallas else "A1 FALLA:\n- " + "\n- ".join(fallas))
    return 1 if fallas else 0


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--sqlserver", default="", help="Sin él, SQLite (vale para la lógica, no para la concurrencia)")
    sys.exit(main(a.parse_args().sqlserver))
