"""Bóveda de evidencia y bitácora de continuidad (fase 10.3, plan 16)."""

import hashlib
import os
import sys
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
from app.dominios.operacion import continuidad, evidencia  # noqa: E402

PDF = b"%PDF-1.7 reporte de la prueba"


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'e.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "EVIDENCE_ACCOUNT", "")
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    for nombre in ("Pagos", "Historia clínica"):
        catalogo.guardar({"name": nombre, "project": nombre.lower()}, "ana@x")
    continuidad.guardar("historia-clinica", {"tier": "N1", "rto": "2h", "rpo": "0", "health_sector": True}, "ana@x")
    yield
    db.reset_engine()


def test_la_retencion_sale_del_servicio_y_el_hash_se_verifica(tmp_path):
    e = evidencia.subir(PDF, "Reporte prueba Q4.pdf", "application/pdf", "pagos", "reporte", "Prueba trimestral", "ana@x")
    assert (e["sha256"], e["retention_years"], e["container"]) == (hashlib.sha256(PDF).hexdigest(), 2, "evidencia-2a")
    salud = evidencia.subir(PDF, "acta.pdf", "application/pdf", "historia-clinica", "plan", None, "ana@x")
    assert (salud["retention_years"], salud["container"]) == (10, "evidencia-10a")
    assert evidencia.verificar(e["id"], "luis@x")["verified_ok"] is True
    # Alguien cambia el archivo por fuera de la plataforma: la verificación lo detecta y queda en la bitácora.
    ruta = next((tmp_path / "evidencia" / "evidencia-2a").rglob("*.pdf"))
    ruta.write_bytes(b"otro contenido")
    assert evidencia.verificar(e["id"], "luis@x")["verified_ok"] is False
    textos = [b["text"] for b in evidencia.bitacora("pagos")]
    assert "NO COINCIDE" in textos[0] and "el hash coincide" in textos[1] and textos[2].startswith("Subió Reporte prueba Q4.pdf")
    ruta.unlink()
    assert evidencia.verificar(e["id"], "luis@x")["verified_ok"] is False  # tampoco está


def test_no_se_sobrescribe_y_se_valida():
    a = evidencia.subir(PDF, "../../etc/passwd", "text/plain", None, "adjunto", None, "ana@x")
    assert a["container"] == "evidencia-2a" and "/" not in evidencia._nombre_seguro("../../etc/passwd")
    b = evidencia.subir(PDF, "../../etc/passwd", "text/plain", None, "adjunto", None, "ana@x")
    assert a["id"] != b["id"] and evidencia.descargar(b["id"])[0] == PDF  # mismo blob, dos registros
    for args, error in [((b"", "x", "", None, "adjunto"), "vacío"), ((PDF, "x", "", None, "otro"), "Tipo"),
                        ((PDF, "x", "", "no-existe", "adjunto"), "servicio"),
                        ((b"x" * (evidencia.MAX_BYTES + 1), "x", "", None, "adjunto"), "supera")]:
        with pytest.raises(evidencia.Invalida, match=error):
            evidencia.subir(*args, None, "ana@x")
    with pytest.raises(evidencia.Invalida, match="Tipo de entrada"):
        evidencia.anotar("pagos", "evidencia", "x", "ana@x")  # esas las agrega la plataforma


def test_blob_nunca_sobrescribe_y_lee_la_politica(monkeypatch):
    llamadas = []

    class R:
        def __init__(self, status, headers=None, content=b""):
            self.status_code, self.headers, self.content = status, headers or {}, content

    monkeypatch.setattr(evidencia.requests, "put", lambda url, **kw: llamadas.append((url, kw["headers"])) or R(409))
    monkeypatch.setattr(evidencia.requests, "get", lambda url, **kw: R(200, {"x-ms-has-immutability-policy": "true"}))
    cred = SimpleNamespace(get_token=lambda scope: SimpleNamespace(token="t"))
    b = evidencia.Blob("stx", cred)
    b.guardar("evidencia-2a", "ab/abc/a.pdf", PDF, "application/pdf")  # 409: ya estaba, es el mismo contenido
    assert llamadas[0][0] == "https://stx.blob.core.windows.net/evidencia-2a/ab/abc/a.pdf" and llamadas[0][1]["If-None-Match"] == "*"
    assert b.politicas() == {"evidencia-2a": True, "evidencia-10a": True}
    monkeypatch.setattr(evidencia.requests, "put", lambda url, **kw: R(403))
    with pytest.raises(evidencia.NoDisponible, match="403"):
        b.guardar("evidencia-2a", "x", PDF, "application/pdf")


def test_rutas_sin_borrar_ni_editar():
    from app.main import app
    app.dependency_overrides[deps.services] = lambda: SimpleNamespace(azure=SimpleNamespace(azure_credentials=None))
    try:
        c = TestClient(app)
        r = c.post("/api/operacion/evidencia?tipo=reporte&nombre=prueba.pdf&servicio=pagos", content=PDF,
                   headers={"Content-Type": "application/pdf"})
        assert r.status_code == 201
        eid = r.json()["id"]
        archivo = c.get(f"/api/operacion/evidencia/{eid}/archivo")
        assert archivo.content == PDF and archivo.headers["content-type"] == "application/octet-stream"
        assert "attachment" in archivo.headers["content-disposition"]
        assert c.post(f"/api/operacion/evidencia/{eid}/verificar").json()["verified_ok"] is True
        assert c.get("/api/operacion/evidencia/999/archivo").status_code == 404
        assert c.post("/api/operacion/evidencia?tipo=x&nombre=a", content=b"1").status_code == 400
        assert c.post("/api/operacion/bitacora", json={"service": "pagos", "kind": "decision", "text": "Se prueba en enero"}).status_code == 201
        assert [b["kind"] for b in c.get("/api/operacion/bitacora?servicio=pagos").json()["items"]] == ["decision", "verificacion", "evidencia"]
        e = c.get("/api/operacion/evidencia/estado").json()
        assert (e["immutable"], e["pieces"], e["policies"]["evidencia-10a"]) == (False, 1, False)
        rutas = {(m, r.path) for r in app.routes for m in getattr(r, "methods", []) if "/api/operacion/evidencia" in r.path or "bitacora" in r.path}
        assert not {m for m, _ in rutas} & {"DELETE", "PUT", "PATCH"}
    finally:
        app.dependency_overrides.clear()
