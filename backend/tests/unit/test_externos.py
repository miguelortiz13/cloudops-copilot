"""Hallazgos de Defender for Cloud y Azure Policy (plan 15, A4): fuentes falsas, recolector real."""

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401

import pytest  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.collectors import findings  # noqa: E402
from app.collectors.common import Contexto  # noqa: E402
from app.core import config  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Base, Finding, Rule  # noqa: E402
from app.providers.azure import externos  # noqa: E402
from app.providers.base import Cuenta, Hallazgo  # noqa: E402
from app.providers.memoria import ProveedorEnMemoria  # noqa: E402

SUB = "11111111-aaaa-4000-8000-000000000001"
ST = f"/subscriptions/{SUB}/resourcegroups/rg/providers/microsoft.storage/storageaccounts/stpagos"
DEFENDER = [{"subscriptionId": SUB, "recurso": ST, "clave": "a1b2", "titulo": "Storage accounts should restrict network access",
             "severidad": "High", "remediacion": "Usa reglas de red.", "descripcion": "Acceso de red sin restringir."}]
POLICY = [{"subscriptionId": SUB, "recurso": ST, "definicion": "d-propia", "definicion_id": "/providers/x/d-propia",
           "asignacion": "etiquetas-obligatorias", "referencia": "requiretag"},
          {"subscriptionId": SUB, "recurso": ST, "definicion": "d-mcsb", "definicion_id": "/providers/x/d-mcsb",
           "asignacion": "SecurityCenterBuiltIn", "referencia": "storagenetwork"}]


def consultar(defender=DEFENDER, policy=POLICY, rota=None):
    def f(kql):
        if rota and rota in kql:
            raise RuntimeError("Resource Graph respondió 403")
        return defender if "securityresources" in kql else policy
    return f


def test_defender_y_policy_sin_duplicar_y_con_nombres_legibles():
    pedidas = []
    nombre = lambda d: pedidas.append(d) or {"displayName": "Require a tag on resources", "description": "Exige la tag."}  # noqa: E731
    r = externos.leer(["defender", "policy"], consultar(), nombre)
    assert [h["rule_id"] for h in r.hallazgos] == ["defender:a1b2", "policy:d-propia"]  # la de SecurityCenterBuiltIn la reporta Defender
    assert r.reglas["defender:a1b2"]["severity_default"] == "alta" and r.reglas["defender:a1b2"]["remediation"] == "Usa reglas de red."
    assert r.reglas["policy:d-propia"]["title"] == "Require a tag on resources" and pedidas == ["/providers/x/d-propia"]
    solo_policy = externos.leer(["policy"], consultar(), lambda d: None)
    assert {h["rule_id"] for h in solo_policy.hallazgos} == {"policy:d-propia", "policy:d-mcsb"}  # sin Defender, entra todo
    assert solo_policy.reglas["policy:d-mcsb"]["title"] == "storagenetwork"  # sin la definición: su referencia
    # Defender configurado pero sin recomendaciones (no habilitado): lo de su iniciativa entra por Policy, no se pierde.
    sin_defender = externos.leer(["defender", "policy"], consultar(defender=[]), lambda d: None)
    assert {h["rule_id"] for h in sin_defender.hallazgos} == {"policy:d-propia", "policy:d-mcsb"}


def test_una_fuente_que_no_responde_no_tumba_la_otra():
    r = externos.leer(["defender", "policy"], consultar(rota="securityresources"), lambda d: None)
    assert r.fuentes_sin_evidencia == {"defender"}
    # Defender no respondió: lo de su iniciativa entra por Policy en vez de perderse.
    assert [h["rule_id"] for h in r.hallazgos] == ["policy:d-propia", "policy:d-mcsb"]


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'e.db'}")
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    yield
    db.reset_engine()


def test_el_recolector_crea_las_reglas_y_no_resuelve_lo_de_una_fuente_caida(base):
    cuenta = Cuenta(uid=f"azure:sub/{SUB}", provider="azure", native_id=SUB, name="prod")
    regla = {"capability": "defender", "title": "Storage accounts should restrict network access", "severity_default": "alta"}
    hallazgo = Hallazgo(rule_id="defender:a1b2", resource_uid=f"azure:{ST}", account_uid=cuenta.uid, severity="alta")
    prov = ProveedorEnMemoria(nombre="azure", lista_cuentas=[cuenta], hallazgos=[hallazgo], reglas_externas={"defender:a1b2": regla})
    ahora = datetime.now(timezone.utc)

    def correr(dias):
        ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, proveedor=prov, cuentas=[cuenta], momento=ahora + timedelta(days=dias))
        with db.session_scope() as s:
            return findings.recolectar(ctx, s)

    assert correr(0).detail["nuevos"] == 1
    with db.session_scope() as s:
        assert s.get(Rule, "defender:a1b2").title == regla["title"]
        estado = lambda: s.scalars(select(Finding.status)).one()  # noqa: E731
        assert estado() == "abierto"
    prov.fuentes_caidas = {"defender"}  # Defender no respondió: no se da por resuelto
    r = correr(1)
    assert r.status == "parcial" and r.detail["sources_without_evidence"] == ["defender"] and r.detail["resueltos"] == 0
    prov.fuentes_caidas, prov.hallazgos = set(), []  # respondió y ya no lo reporta: resuelto
    assert correr(2).detail["resueltos"] == 1
