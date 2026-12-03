"""Catálogo de servicios y scorecards (fase 8.2, plan 13)."""

import os
import sys
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.ai import herramientas  # noqa: E402
from app.collectors import slo  # noqa: E402
from app.core import ajustes, config, deps  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Account, Base, CostDaily, Finding, Incident, Resource, Rule  # noqa: E402
from app.dominios.activos import catalogo  # noqa: E402

AHORA = datetime.now(timezone.utc)
CL, URL = "kubernetes:cluster/lab", "https://tienda.example.com/salud"
COMPLETAS = {"Environment": "dev", "Project": "Tienda", "Owner": "ana@x"}


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 's.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    ajustes.guardar("gobierno", {"tags_obligatorias": ["Environment", "Project", "Owner"]})
    recurso = lambda uid, nombre, tags, iac, cuenta="azure:sub/1", prov="azure", grupo=None: Resource(  # noqa: E731
        uid=uid, provider=prov, account_uid=cuenta, name=nombre, native_type="x", tags=tags, in_iac_state=iac, group_name=grupo,
        first_seen=AHORA, last_seen=AHORA)
    with db.session_scope() as s:
        s.add_all([Account(uid="azure:sub/1", provider="azure", native_id="1", name="sub", first_seen=AHORA, last_seen=AHORA),
                   Account(uid=CL, provider="kubernetes", native_id="lab", name="lab", first_seen=AHORA, last_seen=AHORA),
                   Rule(id="r", capability="secops", title="Regla", severity_default="alta")])
        s.flush()
        s.add_all([recurso("azure:a", "sttienda", COMPLETAS, True), recurso("azure:b", "kvtienda", {"project": "tienda"}, False),
                   recurso("azure:c", "stotro", {"Project": "Pagos"}, True),
                   recurso("k8s:web", "web", {}, None, CL, "kubernetes", "boutique"),
                   recurso("k8s:otro", "otro", {}, None, CL, "kubernetes", "monitoring")])
        s.flush()
        s.add(CostDaily(charge_date=date(2026, 11, 20), account_uid="azure:sub/1", resource_uid="azure:a", service_name="Storage",
                        billed_cost=3.5, effective_cost=3.5, currency="USD", source="query"))
        s.add(Finding(rule_id="r", resource_uid="azure:b", account_uid="azure:sub/1", severity="alta", first_seen=AHORA, last_seen=AHORA))
        for n, (cluster, etiquetas) in enumerate([("lab", {"namespace": "boutique"}), ("lab", {"namespace": "monitoring"}), (None, {"instance": URL})]):
            s.add(Incident(key=f"k{n}", source="alertmanager", cluster=cluster, title=f"Alerta {n}", severity="critica", status="abierto",
                           alerts=[{"name": "X", "labels": etiquetas}], opened_at=AHORA - timedelta(hours=1), last_alert_at=AHORA))
    yield
    db.reset_engine()


TIENDA = {"name": "Tienda en línea", "owner": "ana@x", "repo_url": "https://github.com/x/tienda", "project": "tienda",
          "cluster": "lab", "namespace": "boutique", "check_url": URL}


def controles(d):
    return {c["id"]: c["ok"] for c in d["checks"]}


def test_el_servicio_junta_lo_suyo_y_puntua_solo_lo_que_le_aplica():
    ajustes.guardar("chequeos", {"urls": [URL]})
    slo.anotar(URL, {"ok": True, "ms": 10}, AHORA - timedelta(minutes=10))
    assert catalogo.guardar(TIENDA, "ana@x") == "tienda-en-linea"
    d = catalogo.detalle("tienda-en-linea")
    assert {r["name"] for r in d["resources"]} == {"sttienda", "kvtienda", "web"}  # por tag (sin mayúsculas) y por namespace
    assert d["cost_30d"] == 3.5 and d["findings"] == {"alta": 1} and d["incidents_open"] == 2  # namespace y chequeo
    assert controles(d) == {"dueno": True, "repo": True, "runbook": False, "iac": False, "tags": False, "hallazgos": False,
                            "slo": True, "incidentes": False}
    assert d["score"] == 38 and (d["passed"], d["applicable"]) == (3, 8)
    tags = next(c for c in d["checks"] if c["id"] == "tags")
    assert tags["detail"] == "1 de 2 recursos completos" and "kvtienda" in tags["fix"]


def test_lo_que_no_aplica_no_resta_y_lo_pendiente_se_sugiere():
    catalogo.guardar({"name": "Boutique", "cluster": "lab", "namespace": "boutique"}, "ana@x")
    d = catalogo.detalle("boutique")
    assert controles(d)["iac"] is None and controles(d)["tags"] is None and controles(d)["hallazgos"] is True
    assert d["applicable"] == 6
    sugeridos = catalogo.listar()["suggested"]
    assert {"project": "Pagos", "cluster": None, "namespace": None, "resources": 1} in sugeridos
    assert [x["namespace"] for x in sugeridos if x["cluster"]] == ["monitoring"]  # boutique ya tiene servicio


def test_validaciones_y_rutas():
    from app.main import app
    app.dependency_overrides[deps.services] = lambda: SimpleNamespace(azure=SimpleNamespace(azure_credentials=None))
    try:
        c = TestClient(app)
        malos = [{**TIENDA, "repo_url": "javascript:alert(1)"}, {**TIENDA, "namespace": None}, {"name": "Nada"}, {"name": "***", "project": "x"}]
        assert [c.post("/api/activos/servicios", json=m).status_code for m in malos] == [400] * 4
        assert c.post("/api/activos/servicios", json=TIENDA).status_code == 201
        assert c.post("/api/activos/servicios", json=TIENDA).status_code == 400  # repetido
        r = c.put("/api/activos/servicios/tienda-en-linea", json={**TIENDA, "name": "Tienda", "runbook_url": "https://x.example/r"}).json()
        assert r["slug"] == "tienda-en-linea" and r["name"] == "Tienda" and controles(r)["runbook"] is True
        assert c.get("/api/activos/servicios").json()["items"][0]["slug"] == "tienda-en-linea"
        h = {x.nombre: x for x in herramientas.para_asistente(None)}["servicios"].funcion(nombre="tienda")
        assert h["total"] == 1 and h["muestra"][0]["enlace"] == "#/activos/servicios/tienda-en-linea" and h["muestra"][0]["faltan"]
        assert c.delete("/api/activos/servicios/tienda-en-linea").status_code == 200
        assert c.get("/api/activos/servicios/tienda-en-linea").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_el_listado_se_reusa_un_minuto_y_guardar_lo_renueva(monkeypatch):
    """Plan 15, A2: la evaluación de todos los servicios no se repite por visita, pero un cambio se ve al instante."""
    catalogo.guardar(TIENDA, "ana@x")
    llamadas = []
    original = catalogo._listar
    monkeypatch.setattr(catalogo, "_listar", lambda alcance=None: llamadas.append(alcance) or original(alcance))
    primero = catalogo.listar()
    assert catalogo.listar() is primero and len(llamadas) == 1
    catalogo.guardar({"name": "Boutique", "cluster": "lab", "namespace": "boutique"}, "ana@x")
    assert {x["slug"] for x in catalogo.listar()["items"]} == {"tienda-en-linea", "boutique"} and len(llamadas) == 2
