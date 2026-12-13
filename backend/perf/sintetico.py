"""
Datos sintéticos a escala empresarial (plan 15, etapa A0): un producto grande en Azure con N recursos repartidos en
varias suscripciones, microservicios en AKS, 30 días de costos por recurso, hallazgos e incidentes.

No llama a ninguna nube: los recolectores reales corren contra un proveedor en memoria, así que lo que se mide es el
procesamiento propio de la plataforma (base, modelo de lectura), no la latencia de Azure.

    python -m perf.sintetico --recursos 5000 --suscripciones 30 --base /tmp/a0/base.db --datos /tmp/a0/datos
"""

import argparse
import os
import random
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List

# (tipo nativo, peso en el inventario, costo diario típico en USD). Proporciones de un producto con microservicios en AKS.
TIPOS = [
    ("microsoft.compute/disks", 18, 0.4), ("microsoft.network/networkinterfaces", 14, 0.0),
    ("microsoft.compute/virtualmachinescalesets", 3, 9.0), ("microsoft.containerservice/managedclusters", 1, 4.0),
    ("microsoft.network/privateendpoints", 8, 0.25), ("microsoft.network/networksecuritygroups", 6, 0.0),
    ("microsoft.network/publicipaddresses", 4, 0.12), ("microsoft.storage/storageaccounts", 7, 0.6),
    ("microsoft.keyvault/vaults", 4, 0.03), ("microsoft.sql/servers/databases", 5, 3.5), ("microsoft.sql/servers", 2, 0.0),
    ("microsoft.web/sites", 6, 1.8), ("microsoft.web/serverfarms", 2, 4.5), ("microsoft.insights/components", 4, 0.3),
    ("microsoft.operationalinsights/workspaces", 1, 2.0), ("microsoft.managedidentity/userassignedidentities", 6, 0.0),
    ("microsoft.network/virtualnetworks", 2, 0.0), ("microsoft.containerregistry/registries", 1, 0.17),
    ("microsoft.servicebus/namespaces", 2, 0.33), ("microsoft.cache/redis", 1, 1.3), ("microsoft.network/applicationgateways", 1, 6.0),
    ("microsoft.documentdb/databaseaccounts", 2, 2.4),
]
ENTORNOS = ("dev", "qa", "prod")
REGIONES = ("eastus2", "centralus", "westus2")


def productos(n: int) -> List[str]:
    return [f"prod{i:02d}" for i in range(n)]


def proveedor(recursos: int, suscripciones: int, productos_n: int = 12, dias: int = 30, semilla: int = 7):
    """Un ProveedorEnMemoria con el inventario, los costos y los hallazgos sintéticos."""
    from app.compliance import catalog
    from app.providers.azure.provider import account_uid, canonical_type, resource_uid
    from app.providers.base import CostoDiario, Cuenta, Hallazgo, Recurso
    from app.providers.memoria import ProveedorEnMemoria

    rnd = random.Random(semilla)
    subs = [f"{i:08x}-0000-4000-8000-{i:012x}" for i in range(1, suscripciones + 1)]
    cuentas = [Cuenta(uid=account_uid(s), provider="azure", native_id=s, name=f"sub-{'prod' if i % 3 == 0 else 'np'}-{i:02d}")
               for i, s in enumerate(subs)]
    tipos, pesos = [t[0] for t in TIPOS], [t[1] for t in TIPOS]
    costo_tipo = {t: c for t, _, c in TIPOS}
    lista, filas, hallazgos = [], [], []
    hasta = date.today() - timedelta(days=1)
    reglas = [r.id for r in catalog.REGLAS.values() if r.proveedor == "azure"]
    prods = productos(productos_n)
    for i in range(recursos):
        s = rnd.randrange(suscripciones)
        tipo = rnd.choices(tipos, pesos)[0]
        producto, entorno = rnd.choice(prods), ENTORNOS[s % 3]
        rg = f"rg-{producto}-{entorno}-{rnd.randrange(4)}"
        nombre = f"{tipo.rsplit('/', 1)[-1][:6]}-{producto}-{entorno}-{i:05d}"
        rid = f"/subscriptions/{subs[s]}/resourceGroups/{rg}/providers/{tipo}/{nombre}"
        tags = {"Project": producto, "Environment": entorno, "ManagedBy": "terraform" if rnd.random() < 0.8 else "manual",
                "Owner": f"equipo-{producto}@contoso.example"} if rnd.random() < 0.85 else {}
        r = Recurso(uid=resource_uid(rid), provider="azure", account_uid=cuentas[s].uid, native_id=rid, name=nombre,
                    native_type=tipo, canonical_type=canonical_type(tipo), region=rnd.choice(REGIONES), group_name=rg, tags=tags)
        lista.append(r)
        base = costo_tipo[tipo] * (2.5 if entorno == "prod" else 1.0) * rnd.uniform(0.5, 1.5)
        if base > 0:
            for d in range(dias):
                monto = Decimal(str(round(base * rnd.uniform(0.9, 1.1), 4)))
                filas.append(CostoDiario(charge_date=hasta - timedelta(days=d), account_uid=r.account_uid, resource_uid=r.uid,
                                         service_name=tipo.split("/")[0].replace("microsoft.", ""), billed_cost=monto,
                                         effective_cost=monto, currency="USD"))
        if rnd.random() < 0.12:
            for regla in rnd.sample(reglas, rnd.randint(1, 2)):
                hallazgos.append(Hallazgo(rule_id=regla, resource_uid=r.uid, account_uid=r.account_uid,
                                          severity=rnd.choice(("critica", "alta", "media", "baja")), details={"name": nombre}))
    return ProveedorEnMemoria(nombre="azure", lista_cuentas=cuentas, lista_recursos=lista, filas_costo=filas, hallazgos=hallazgos)


def extras(recursos: int, productos_n: int, clusters: int, servicios_por_producto: int, semilla: int = 7) -> Dict[str, int]:
    """Incidentes de AKS y el catálogo de servicios (productos → microservicios)."""
    from app.db import engine as db
    from app.db.models import Incident
    from app.dominios.activos import catalogo

    rnd = random.Random(semilla)
    ahora, prods = datetime.now(timezone.utc), productos(productos_n)
    with db.session_scope() as s:
        for i in range(max(20, recursos // 50)):
            cluster, ns = f"aks-{i % clusters:02d}", f"{rnd.choice(prods)}-svc{rnd.randrange(servicios_por_producto)}"
            abierto = ahora - timedelta(hours=rnd.randrange(1, 24 * 30))
            s.add(Incident(key=f"sint-{i}", source="alertmanager", cluster=cluster, title=f"KubePodCrashLooping {ns}",
                           severity=rnd.choice(("critica", "alta", "media")), status=rnd.choice(("abierto", "resuelto", "resuelto")),
                           alerts=[{"name": "KubePodCrashLooping", "labels": {"namespace": ns}}], opened_at=abierto,
                           last_alert_at=abierto, diagnosis_tools=[]))
    n = 0
    for p in prods:
        for k in range(servicios_por_producto):
            catalogo.guardar({"name": f"{p} svc{k}", "project": p, "cluster": f"aks-{k % clusters:02d}", "namespace": f"{p}-svc{k}",
                              "owner": f"equipo-{p}@contoso.example"}, "sintetico")
            n += 1
    return {"incidentes": max(20, recursos // 50), "servicios": n}


def poblar(recursos: int, suscripciones: int, productos_n: int = 12, clusters: int = 10, servicios_por_producto: int = 5) -> Dict:
    """Crea el esquema, corre los recolectores reales sobre el proveedor sintético y devuelve lo que tardó cada paso."""
    from app.collectors import classification, costs, findings, inventory, run
    from app.collectors.common import Contexto
    from app.db import engine as db
    from app.db.models import Base

    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    t0 = time.monotonic()
    prov = proveedor(recursos, suscripciones, productos_n)
    tiempos = {"generar_en_memoria": round(time.monotonic() - t0, 2)}
    ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, proveedor=prov, cuentas=prov.lista_cuentas)
    for nombre, funcion in (("inventory", inventory.recolectar), ("classification", classification.recolectar),
                            ("costs", costs.recolectar), ("findings", findings.recolectar), ("readmodel", run.precalcular_vistas)):
        t = time.monotonic()
        estado = run.ejecutar(nombre, funcion, ctx)
        tiempos[nombre] = round(time.monotonic() - t, 2)
        tiempos[f"{nombre}_estado"] = estado
    t = time.monotonic()
    tiempos.update(extras(recursos, productos_n, clusters, servicios_por_producto))
    tiempos["incidentes_y_catalogo"] = round(time.monotonic() - t, 2)
    tiempos.update(recursos=len(prov.lista_recursos), filas_costo=len(prov.filas_costo), hallazgos=len(prov.hallazgos))
    return tiempos


def _entorno(base: str, datos: str) -> None:
    """
    Base y DATA_DIR de esta escala, también si la configuración ya se había cargado (varias escalas en un proceso).
    `base`: una URL de SQLAlchemy (p. ej. SQL Server en Docker) o la ruta de un archivo SQLite.
    """
    url = base if "://" in base else f"sqlite:///{base}"
    os.environ.update({"CLOUDOPS_SKIP_DOTENV": "1", "DATABASE_URL": url, "DATA_DIR": datos, "AUTH_ENABLED": "false"})
    import sys
    from pathlib import Path

    if "app.core.config" in sys.modules:
        config = sys.modules["app.core.config"]
        config.DATABASE_URL, config.DATA_DIR = url, Path(datos)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--recursos", type=int, default=5000)
    a.add_argument("--suscripciones", type=int, default=30)
    a.add_argument("--base", required=True)
    a.add_argument("--datos", required=True)
    args = a.parse_args()
    _entorno(args.base, args.datos)
    print(poblar(args.recursos, args.suscripciones))
