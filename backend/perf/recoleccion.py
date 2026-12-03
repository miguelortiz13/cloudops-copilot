"""
Recolección a escala (plan 15, A3): primera carga y un día cualquiera después, con los recolectores reales sobre el
proveedor sintético. Lo que se mide es el trabajo de la plataforma (base y modelo de lectura), no la latencia de Azure:
el inventario es una consulta paginada de Resource Graph y los costos salen de las exportaciones FOCUS.

    A0_SQL_PASSWORD=... python -m perf.recoleccion --recursos 15000 --sqlserver mssql+mssqlpython://sa@127.0.0.1:14330
"""

import argparse
import random
import tempfile
import time
from dataclasses import replace
from datetime import timedelta
from typing import Dict

from perf import medir, sintetico

PASOS = ("inventory", "classification", "costs", "findings", "readmodel")


def _correr(prov, momento) -> Dict[str, float]:
    from app.collectors import classification, costs, findings, inventory, run
    from app.collectors.common import Contexto

    ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, proveedor=prov, cuentas=prov.lista_cuentas, momento=momento)
    funciones = {"inventory": inventory.recolectar, "classification": classification.recolectar, "costs": costs.recolectar,
                 "findings": findings.recolectar, "readmodel": run.precalcular_vistas}
    tiempos = {}
    for paso in PASOS:
        t = time.monotonic()
        estado = run.ejecutar(paso, funciones[paso], ctx)
        tiempos[paso] = round(time.monotonic() - t, 1)
        if estado not in ("ok", "parcial"):
            raise RuntimeError(f"{paso}: {estado}")
    return tiempos


def otro_dia(prov, semilla: int = 11):
    """El día siguiente: 1 % de bajas, 1 % de altas, hallazgos que se resuelven y aparecen, y un día más de costos."""
    rnd = random.Random(semilla)
    n = len(prov.lista_recursos)
    quedan = rnd.sample(prov.lista_recursos, n - n // 100)
    nuevos = [replace(r, uid=r.uid + "-b", native_id=r.native_id + "-b", name=r.name + "-b") for r in rnd.sample(quedan, n // 100)]
    vivos = {r.uid for r in quedan + nuevos}
    hallazgos = [h for h in prov.hallazgos if h.resource_uid in vivos and rnd.random() > 0.05]
    hallazgos += [replace(h, resource_uid=r.uid, account_uid=r.account_uid) for h, r in zip(prov.hallazgos[:n // 200], nuevos)]
    costos = [replace(f, charge_date=f.charge_date + timedelta(days=1)) for f in prov.filas_costo if f.resource_uid in vivos]
    return replace(prov, lista_recursos=quedan + nuevos, hallazgos=hallazgos, filas_costo=costos)


def main(recursos: int, suscripciones: int, servidor: str) -> None:
    from app.db import engine as db
    from app.db.models import Base

    datos = tempfile.mkdtemp(prefix="a3-")
    url = medir._sqlserver(servidor, f"a3_{recursos}", True) if servidor else f"{datos}/base.db"
    sintetico._entorno(url, datos)
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    try:
        prov = sintetico.proveedor(recursos, suscripciones)
        from app.collectors.common import ahora

        hoy = ahora()
        primera = _correr(prov, hoy)
        segunda = _correr(otro_dia(prov), hoy + timedelta(days=1))
    finally:
        db.reset_engine()
        if servidor:
            medir._sqlserver(servidor, f"a3_{recursos}", False)
    print(f"| Paso | Primera carga | Un día después |  ({recursos} recursos, {suscripciones} suscripciones, "
          f"{'SQL Server' if servidor else 'SQLite'})\n|---|---|---|")
    for paso in PASOS:
        print(f"| {paso} | {primera[paso]} s | {segunda[paso]} s |")
    print(f"| **Total** | **{round(sum(primera.values()), 1)} s** | **{round(sum(segunda.values()), 1)} s** |")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--recursos", type=int, default=15000)
    a.add_argument("--suscripciones", type=int, default=30)
    a.add_argument("--sqlserver", default="")
    args = a.parse_args()
    main(args.recursos, args.suscripciones, args.sqlserver)
