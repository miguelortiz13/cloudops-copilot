"""Continuidad de servicios: el BIA cargado por servicio (fase 10.1, plan 16)."""

import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core import config, deps  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.dominios.activos import catalogo  # noqa: E402
from app.dominios.operacion import continuidad  # noqa: E402

HOY = date.today().isoformat()
PAGOS = {"tier": "N1", "rto": "1h", "rpo": "15m", "mtpd": "4h", "bia_ref": "BIA §3.1", "drp_ref": "DRP §5", "reviewed_at": HOY}


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    for nombre in ("Pagos", "Base de clientes"):
        catalogo.guardar({"name": nombre, "project": nombre.lower()}, "ana@x")
    yield
    db.reset_engine()


def item(slug):
    return next(i for i in continuidad.estado()["items"] if i["slug"] == slug)


@pytest.mark.parametrize("valor,minutos", [("90", 90), (90, 90), ("4h", 240), ("1,5h", 90), ("1d", 1440), ("30 min", 30)])
def test_tiempos_en_minutos_o_con_unidad(valor, minutos):
    assert continuidad.minutos(valor, "RTO") == minutos


@pytest.mark.parametrize("cambio,error", [
    ({"tier": "N4"}, "N1, N2 o N3"), ({"rto": "pronto"}, "no es un tiempo"), ({"rto": "0"}, "fuera de rango"),
    ({"rto": "2d", "mtpd": "1d"}, "MTPD no puede ser menor"), ({"rpo": None}, "obligatorios"),
    ({"reviewed_at": (date.today() + timedelta(days=1)).isoformat()}, "futura"), ({"depends_on": ["pagos"]}, "sí mismo"),
    ({"depends_on": ["no-existe"]}, "no están en el catálogo"),
])
def test_el_bia_se_valida(cambio, error):
    with pytest.raises(continuidad.Invalido, match=error):
        continuidad.guardar("pagos", {**PAGOS, **cambio}, "ana@x")


def test_sin_bia_queda_a_la_vista_y_con_bia_queda_documentado_no_probado():
    assert item("pagos")["status"] == "sin_bia"
    continuidad.guardar("pagos", {**PAGOS, "rpo": "0"}, "ana@x")  # RPO 0: sin pérdida de datos tolerable
    p = item("pagos")
    assert (p["status"], p["tier"], p["rto_minutes"], p["rpo_minutes"], p["mtpd_minutes"]) == ("documentado", "N1", 60, 0, 240)
    assert p["review_overdue"] is False and p["last_test"] is None
    r = continuidad.estado()["summary"]
    assert (r["with_bia"], r["without_bia"], r["documented_only"], r["tested"], r["by_tier"]["N1"]) == (1, 1, 1, 0, 1)
    assert continuidad.estado()["items"][0]["slug"] == "pagos"  # N1 primero


def test_una_dependencia_mas_lenta_o_sin_bia_se_avisa():
    continuidad.guardar("pagos", {**PAGOS, "depends_on": ["Base de clientes"]}, "ana@x")
    assert "que no tiene BIA" in item("pagos")["notes"][0]
    continuidad.guardar("base-de-clientes", {"tier": "N2", "rto": "4h", "rpo": "1h"}, "ana@x")
    assert item("pagos")["notes"] == ["Depende de Base de clientes, que recupera en 4 h: no alcanza su RTO de 1 h."]
    assert item("base-de-clientes")["review_overdue"] is True  # sin fecha de revisión del BIA


def test_importar_previsualiza_crea_y_es_todo_o_nada():
    filas = [
        {"Servicio": "Pagos", "Nivel": "n1", "RTO": "1h", "RPO": "15m", "Salud": "sí", "Depende de": "Portal"},
        {"Servicio": "Portal", "Proyecto": "portal", "Nivel": "N2", "RTO": "4h", "RPO": "1h", "Dueño": "web@x"},
    ]
    vista = continuidad.importar(filas, "ana@x", aplicar=False)
    assert (vista["create"], vista["update"], vista["errors"], vista["applied"]) == (["portal"], ["pagos"], [], False)
    assert item("pagos")["status"] == "sin_bia"  # la vista previa no guarda
    malo = continuidad.importar(filas + [{"Servicio": "Nuevo", "Nivel": "N3", "RTO": "1d", "RPO": "1d"}], "ana@x", aplicar=True)
    assert malo["applied"] is False and malo["errors"][0]["row"] == 4 and "proyecto" in malo["errors"][0]["error"]
    assert item("pagos")["status"] == "sin_bia"  # con un error no se guarda ninguna fila
    assert continuidad.importar(filas, "ana@x", aplicar=True)["applied"] is True
    assert item("pagos")["health_sector"] is True and item("pagos")["depends_on"] == ["portal"]
    assert item("portal")["owner"] == "web@x"
    repetido = continuidad.importar(filas + [filas[0]], "ana@x", aplicar=False)
    assert "Repite el servicio de la fila 2" in repetido["errors"][0]["error"]


def test_rutas_y_borrar_el_servicio_borra_su_bia():
    from app.main import app
    app.dependency_overrides[deps.services] = lambda: SimpleNamespace(azure=SimpleNamespace(azure_credentials=None))
    try:
        c = TestClient(app)
        assert c.put("/api/operacion/continuidad/pagos", json={**PAGOS, "tier": "N9"}).status_code == 400
        assert c.put("/api/operacion/continuidad/no-existe", json=PAGOS).status_code == 404
        r = c.put("/api/operacion/continuidad/pagos", json={**PAGOS, "rto": 60})
        assert r.status_code == 200 and r.json()["rto_minutes"] == 60
        assert c.get("/api/operacion/continuidad").json()["summary"]["with_bia"] == 1
        imp = c.post("/api/operacion/continuidad/importar", json={"rows": [{"servicio": "Pagos", "nivel": "N2", "rto": "2h", "rpo": "1h"}]})
        assert imp.json()["update"] == ["pagos"] and imp.json()["applied"] is False
        assert c.delete("/api/operacion/continuidad/pagos").status_code == 200
        assert c.delete("/api/operacion/continuidad/pagos").status_code == 404
        continuidad.guardar("pagos", PAGOS, "ana@x")
        assert c.delete("/api/activos/servicios/pagos").status_code == 200
        assert continuidad.estado()["summary"]["with_bia"] == 0
    finally:
        app.dependency_overrides.clear()
