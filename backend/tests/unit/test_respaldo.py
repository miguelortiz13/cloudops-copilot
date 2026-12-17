"""Postura de respaldo y reglas dr.* (fase 10.2, plan 16)."""

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.collectors import findings  # noqa: E402
from app.collectors.common import Contexto  # noqa: E402
from app.collectors.run import ejecutar, RECOLECTORES  # noqa: E402
from app.core import config  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Account, Base, Finding, Resource  # noqa: E402
from app.dominios.activos import catalogo  # noqa: E402
from app.dominios.operacion import continuidad  # noqa: E402
from app.providers.azure import respaldo as arg  # noqa: E402
from app.providers.base import ResultadoSeguridad  # noqa: E402

AHORA = datetime.now(timezone.utc).replace(microsecond=0)
SUB = "00000000-0000-0000-0000-000000000001"
RG = f"/subscriptions/{SUB}/resourcegroups/rg"


def rid(tipo, nombre):
    return f"{RG}/providers/{tipo}/{nombre}"


VM, ST, SQL, COSMOS, PG = (rid("microsoft.compute/virtualmachines", "vmpagos"), rid("microsoft.storage/storageaccounts", "stpagos"),
                           rid("microsoft.sql/servers", "sqlpagos/databases/pagos"), rid("microsoft.documentdb/databaseaccounts", "cosmospagos"),
                           rid("microsoft.dbforpostgresql/flexibleservers", "pgintranet"))
VMV, VAULT = rid("microsoft.compute/virtualmachines", "vmvieja"), rid("microsoft.recoveryservices/vaults", "rsv")
RECURSOS = [
    {"subscriptionId": SUB, "id": VM, "name": "vmpagos", "type": "microsoft.compute/virtualmachines"},
    {"subscriptionId": SUB, "id": VMV, "name": "vmvieja", "type": "microsoft.compute/virtualmachines"},
    {"subscriptionId": SUB, "id": ST, "name": "stpagos", "type": "microsoft.storage/storageaccounts", "replicacion": "Standard_LRS"},
    {"subscriptionId": SUB, "id": SQL, "name": "pagos", "type": "microsoft.sql/servers/databases", "sql_redundancia": "Local"},
    {"subscriptionId": SUB, "id": COSMOS, "name": "cosmospagos", "type": "microsoft.documentdb/databaseaccounts",
     "cosmos_respaldo": "Continuous", "cosmos_regiones": 2},
    {"subscriptionId": SUB, "id": PG, "name": "pgintranet", "type": "microsoft.dbforpostgresql/flexibleservers", "flex_geo": "Disabled",
     "flex_retencion": 7},
    {"subscriptionId": SUB, "id": VAULT, "name": "rsv", "type": "microsoft.recoveryservices/vaults", "inmutable": "Disabled",
     "borrado_suave": "Enabled"},
]
ELEMENTOS = [
    {"recurso": VMV, "boveda": VAULT, "ultimo": (AHORA - timedelta(hours=30)).isoformat(), "estado": "Completed",
     "proteccion": "Protected", "politica": "diaria"},
    {"recurso": VM, "boveda": VAULT, "ultimo": None, "estado": None, "proteccion": "ProtectionStopped"},
]


def test_postura_desde_resource_graph():
    filas = {f["name"]: f for f in arg.postura(RECURSOS, ELEMENTOS)}
    assert filas["vmpagos"]["protected"] is False  # protección detenida no cuenta
    assert filas["vmvieja"]["protected"] is True and filas["vmvieja"]["source"] == "azure_backup" and filas["vmvieja"]["policy"] == "diaria"
    assert (filas["stpagos"]["protected"], filas["stpagos"]["geo_redundant"]) == (False, False)
    assert (filas["pagos"]["source"], filas["pagos"]["rpo_minutes"], filas["pagos"]["geo_redundant"]) == ("sql_pitr", 10, False)
    assert (filas["cosmospagos"]["source"], filas["cosmospagos"]["geo_redundant"]) == ("cosmos_continuous", True)
    assert filas["pgintranet"]["protected"] is True and filas["pgintranet"]["details"]["retention_days"] == 7
    assert filas["rsv"]["kind"] == "vault" and filas["rsv"]["details"]["immutability"] == "Disabled"
    assert arg._geo_storage("Standard_RAGZRS") and not arg._geo_storage("Premium_ZRS")


class Proveedor:
    def __init__(self, filas=None, falla=False):
        self.filas, self.falla = filas, falla

    def evaluar_reglas(self, cuentas):
        return ResultadoSeguridad([])

    def postura_respaldo(self, cuentas):
        if self.falla:
            raise RuntimeError("Resource Graph no respondió")
        return [{**f, "resource_uid": f"azure:{f['resource_id']}", "account_uid": f"azure:sub/{SUB}"}
                for f in arg.postura(RECURSOS, ELEMENTOS)]


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'r.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    catalogo._olvidar()
    with db.session_scope() as s:
        s.add(Account(uid=f"azure:sub/{SUB}", provider="azure", native_id=SUB, name="lab", first_seen=AHORA, last_seen=AHORA))
        s.flush()
        for r in RECURSOS:
            proyecto = "intranet" if r["name"] == "pgintranet" else None if r["name"] == "rsv" else "pagos"
            s.add(Resource(uid=f"azure:{r['id']}", provider="azure", account_uid=f"azure:sub/{SUB}", name=r["name"], native_type=r["type"],
                           tags={"Project": proyecto} if proyecto else {}, first_seen=AHORA, last_seen=AHORA))
    catalogo.guardar({"name": "Pagos", "project": "pagos"}, "ana@x")
    catalogo.guardar({"name": "Intranet", "project": "intranet"}, "ana@x")
    continuidad.guardar("pagos", {"tier": "N1", "rto": "1h", "rpo": "4h"}, "ana@x")
    continuidad.guardar("intranet", {"tier": "N3", "rto": "1d", "rpo": "1d"}, "ana@x")
    catalogo._olvidar()
    yield
    db.reset_engine()


def ctx(proveedor):
    return Contexto(azure=None, inventory=None, cost=None, secops=None, subscription_ids=[SUB], momento=AHORA, proveedor=proveedor)


def abiertos():
    with db.session_scope() as s:
        return {(f.rule_id, f.resource_uid.rsplit("/", 1)[-1], f.severity) for f in s.scalars(select(Finding).where(Finding.status == "abierto"))}


def test_reglas_dr_con_el_bia_de_cada_servicio():
    assert list(RECOLECTORES).index("respaldo") < list(RECOLECTORES).index("findings")
    c = ctx(Proveedor())
    assert ejecutar("respaldo", RECOLECTORES["respaldo"], c) == "ok"
    assert ejecutar("findings", RECOLECTORES["findings"], c) == "ok"
    assert abiertos() == {
        ("dr.backup.not-configured", "vmpagos", "alta"),  # N1 sin respaldo (la protección se detuvo)
        ("dr.backup.not-configured", "stpagos", "alta"),
        ("dr.backup.stale", "vmvieja", "alta"),  # 30 h contra un RPO de 4 h
        ("dr.no-geo-redundancy", "stpagos", "media"), ("dr.no-geo-redundancy", "pagos", "media"),  # N1 sin copia en otra región
        ("dr.vault.not-immutable", "rsv", "alta"),
    }  # pgintranet es N3: ni respaldo ni geo se exigen; cosmos continuo y en 2 regiones cumple


def test_sin_postura_reciente_no_se_resuelve_nada():
    c = ctx(Proveedor())
    ejecutar("respaldo", RECOLECTORES["respaldo"], c)
    ejecutar("findings", RECOLECTORES["findings"], c)
    antes = abiertos()
    c.proveedor = Proveedor(falla=True)
    assert ejecutar("respaldo", RECOLECTORES["respaldo"], c) == "error"
    assert ejecutar("findings", RECOLECTORES["findings"], c) == "parcial"  # dr.* sin evidencia: nada se da por resuelto
    assert abiertos() == antes


def test_continuidad_muestra_el_respaldo_de_cada_servicio():
    c = ctx(Proveedor())
    ejecutar("respaldo", RECOLECTORES["respaldo"], c)
    e = continuidad.estado()
    pagos = next(i for i in e["items"] if i["slug"] == "pagos")["backup"]
    assert (pagos["data"], pagos["protected"], pagos["issues"]) == (5, 3, 5)
    vieja = next(r for r in pagos["resources"] if r["name"] == "vmvieja")
    assert vieja["meets_rpo"] is False and 30 * 60 <= vieja["rpo_real_minutes"] < 31 * 60
    sql = next(r for r in pagos["resources"] if r["name"] == "pagos")
    assert (sql["rpo_real_minutes"], sql["meets_rpo"], sql["issues"]) == (10, True, ["dr_sin_geo"])
    assert e["summary"]["unprotected"] == 2 and e["vaults"][0]["immutability"] == "Disabled"


def test_un_proveedor_sin_postura_no_evalua_dr():
    with db.session_scope() as s:
        r = findings.recolectar(ctx(type("SinRespaldo", (), {"evaluar_reglas": lambda self, c: ResultadoSeguridad([])})()), s)
    assert r.status == "ok" and abiertos() == set()
