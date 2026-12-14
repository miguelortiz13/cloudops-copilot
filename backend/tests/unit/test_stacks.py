"""Stacks (fase 9.2-9.6): manifiesto, PR por tipo de solicitud, check, verificación y ciclo de vida. GitHub es de mentira."""

import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402
import test_golden_paths  # noqa: E402

PROYECTOS = test_golden_paths.PROYECTOS
cliente = test_golden_paths.cliente  # el fixture con GitHub de mentira

from app.db import engine as db  # noqa: E402
from app.db.models import GoldenPathRequest, Resource, Service  # noqa: E402
from app.dominios.activos import golden_paths, stacks  # noqa: E402

DEV = {**PROYECTOS, "nexpos": {**PROYECTOS["nexpos"], "environment": "dev"}}
STACK = {"kind": "stack", "path": "web-api", "name": "pagos", "reason": "API de pagos del POS",
         "manifest": {"tier": "S", "apps": ["api"], "sql": True, "storage": {"containers": ["recibos"], "queues": ["cobros"]},
                      "jobs": {"cierre": "0 3 * * *"}}}


def _hoy():
    return datetime.now(timezone.utc).date()


def test_el_manifiesto_rechaza_lo_que_no_conoce_y_limpia_lo_demas():
    p = {**PROYECTOS["nexpos"], "environment": "dev"}
    m = stacks.validar("web-api", p, {"apps": ["api", "api"], "jobs": {"zz": " 0 3 * * * "}})
    assert (m["apps"], m["jobs"], m["storage"], m["sql"]) == (["api"], {"zz": "0 3 * * *"}, None, False)
    assert stacks.validar("worker", p, {"jobs": {"cola": "*/5 * * * *"}})["storage"] == {"containers": [], "queues": ["trabajos"]}
    for malo in ({"extra": 1}, {"tier": "L"}, {"apps": ["A"]}, {"apps": ["a1", "a2", "a3", "a4", "a5", "a6"]}, {"jobs": {"xx": "rm -rf"}},
                 {"storage": {"containers": ["../x"]}}, {"expires_on": (_hoy() + timedelta(days=30)).isoformat()},
                 {"jobs": {"xx": "0 3 * * * ; curl"}}):
        with pytest.raises(golden_paths.PedidoInvalido):
            stacks.validar("web-api", p, malo)
    with pytest.raises(golden_paths.PedidoInvalido):
        stacks.validar("worker", p, {"apps": ["api"], "jobs": {"xx": "0 3 * * *"}})
    with pytest.raises(golden_paths.PedidoInvalido):  # efímero solo en dev o lab
        stacks.validar("web-api", {**p, "environment": "prod"}, {"expires_on": (_hoy() + timedelta(days=3)).isoformat()})
    assert stacks.diferencias({"tier": "S", "apps": ["api"]}, {"tier": "M", "apps": ["api", "web"]})


def test_el_codigo_del_stack_pasa_terraform_fmt(monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(DEV))
    m = stacks.validar("web-api", {**DEV["nexpos"]}, STACK["manifest"])
    g = stacks.generar("web-api", "nexpos", "pagos", m, 9, "dev@x.com")
    assert g["ok"] and g["file"].endswith("stack_pagos.tf") and 'request_id  = "9"' in g["code"]
    assert "stack-web-api?ref=" + golden_paths.VERSION in g["code"] and "module.cae.id" in g["code"]
    if shutil.which("terraform"):
        r = subprocess.run(["terraform", "fmt", "-check", "-"], input=g["code"], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout


def test_stack_cambio_y_baja_abren_su_pr_y_el_ciclo_de_vida_cierra(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(DEV))
    vista = cliente.post("/api/activos/golden-paths/vista-stack", headers=cliente.como("nexpos"),
                         json={"path": "web-api", "project": "nexpos", "name": "pagos", "manifest": STACK["manifest"]}).json()
    assert "ok" in vista, vista
    assert vista["ok"] and vista["approval"]["auto"] and vista["cost_usd"] == 1.1
    r = cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={**STACK, "project": "nexpos"}).json()
    assert (r["status"], r["label"], r["manifest"]["tier"]) == ("abierto", "Stack API web pagos", "S")
    assert any(m == "PUT" and ruta.endswith("/contents/infra/terraform/stack_pagos.tf") for m, ruta, _, _ in cliente.github.llamadas)
    stack_id = r["id"]
    # Un cambio sobre un stack que no está fusionado no se pide.
    assert cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={
        "kind": "cambio", "project": "nexpos", "name": "pagos", "parent_id": stack_id, "reason": "más apps",
        "manifest": {**STACK["manifest"], "apps": ["api", "web"]}}).status_code == 400

    # El PR se fusiona y aparecen sus recursos con la tag StackRequest: queda activo y entra al catálogo.
    with db.session_scope() as s:
        s.get(GoldenPathRequest, stack_id).status = "fusionado"
        s.add(Resource(uid="/sub/rg/ca-pagos", account_uid="a", provider="azure", name="ca-pagos", native_type="ca",
                       tags={"StackRequest": str(stack_id), "Service": "pagos"}, first_seen=datetime.now(timezone.utc),
                       last_seen=datetime.now(timezone.utc)))
    assert stacks.verificar()["activos"] == 1
    with db.session_scope() as s:
        assert s.get(GoldenPathRequest, stack_id).status == "activo"
        assert s.query(Service).filter_by(slug="pagos").one().product == "nexpos"
    assert "stack:pagos" in golden_paths.conectables("nexpos")

    # Un cambio: PUT sobre el archivo existente, con su diff y delta de costo.
    cliente.github.existe = True
    c = cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={
        "kind": "cambio", "project": "nexpos", "name": "x", "parent_id": stack_id, "reason": "una app web",
        "manifest": {**STACK["manifest"], "apps": ["api", "web"]}}).json()
    assert c["status"] == "abierto" and c["label"] == "Cambio en el stack pagos" and c["diff"] and c["cost_delta"] == 0
    put = [cu for m, ruta, _, cu in cliente.github.llamadas if m == "PUT" and "stack_pagos" in ruta][-1]
    assert put["sha"] == "x"
    # El check: editar a mano un stack no pasa; lo generado sí.
    with db.session_scope() as s:
        f = s.get(GoldenPathRequest, c["id"])
        s.expunge(f)
    assert golden_paths.evaluar(f, golden_paths.de_solicitud(f)["code"])[0]
    assert not golden_paths.evaluar(f, golden_paths.de_solicitud(f)["code"] + "\n# a mano\n")[0]
    with db.session_scope() as s:
        s.get(GoldenPathRequest, c["id"]).status = "fusionado"
    assert stacks.verificar()["cambios"] == 1
    with db.session_scope() as s:
        assert json.loads(s.get(GoldenPathRequest, stack_id).manifest)["apps"] == ["api", "web"]

    # La baja borra el archivo; al fusionarla el stack queda retirado y sale del catálogo.
    b = cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={
        "kind": "baja", "project": "nexpos", "name": "x", "parent_id": stack_id, "reason": "ya no se usa"}).json()
    assert b["status"] == "en_revision"  # la baja siempre la revisa un administrador
    b = cliente.aprobar(b["id"]).json()
    assert b["status"] == "abierto" and any(m == "DELETE" and "stack_pagos" in ruta for m, ruta, _, _ in cliente.github.llamadas)
    with db.session_scope() as s:
        f = s.get(GoldenPathRequest, b["id"])
        s.expunge(f)
    assert golden_paths.evaluar(f, None)[0] and not golden_paths.evaluar(f, "algo")[0]
    with db.session_scope() as s:
        s.get(GoldenPathRequest, b["id"]).status = "fusionado"
    assert stacks.verificar()["bajas"] == 1
    with db.session_scope() as s:
        assert s.get(GoldenPathRequest, stack_id).status == "retirado" and s.query(Service).count() == 0


def test_sin_recursos_queda_incompleto_y_el_efimero_vencido_recibe_su_baja(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(DEV))
    vence = (_hoy() + timedelta(days=2)).isoformat()
    r = cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={
        **STACK, "project": "nexpos", "name": "demo", "manifest": {"tier": "S", "expires_on": vence}}).json()
    assert r["status"] == "abierto" and r["expires_on"] == vence
    with db.session_scope() as s:
        f = s.get(GoldenPathRequest, r["id"])
        f.status, f.updated_at = "fusionado", datetime.now(timezone.utc) - timedelta(hours=49)
    assert stacks.verificar()["incompletos"] == 1
    cliente.github.existe = True
    cuenta = stacks.verificar(datetime.now(timezone.utc) + timedelta(days=3))
    assert cuenta["efimeros"] == 1
    with db.session_scope() as s:
        baja = s.query(GoldenPathRequest).filter_by(kind="baja", parent_id=r["id"]).one()
        assert (baja.status, baja.requested_by, baja.auto_approved) == ("abierto", "política de plataforma", True)
    assert stacks.verificar(datetime.now(timezone.utc) + timedelta(days=4))["efimeros"] == 0  # una sola baja


def test_presupuesto_del_proyecto_y_nombre_repetido(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({**DEV, "nexpos": {**DEV["nexpos"], "budget_usd": 2}}))
    pedir = lambda **k: cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={**STACK, "project": "nexpos", **k})  # noqa: E731
    assert pedir().status_code == 201
    r = pedir(name="otro")
    assert r.status_code == 400 and "presupuesto" in r.json()["detail"]
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(DEV))
    assert "Ya hay" in pedir().json()["detail"]


def test_una_especial_aprobada_vence_y_su_pr_vinculado_lo_refleja(cliente):
    r = cliente.post("/api/activos/golden-paths", headers=cliente.como("nexpos"), json={
        "kind": "especial", "project": "nexpos", "name": "redis-cache", "reason": "caché de sesiones", "cost_usd": 15}).json()
    hasta = _hoy() + timedelta(days=10)
    malo = cliente.post(f"/api/activos/golden-paths/{r['id']}/aprobar", headers=cliente.como("admin"),
                        json={"until": (_hoy() + timedelta(days=500)).isoformat()})
    assert malo.status_code == 400
    r = cliente.post(f"/api/activos/golden-paths/{r['id']}/aprobar", headers=cliente.como("admin"), json={"until": hasta.isoformat()}).json()
    assert (r["status"], r["expires_on"], r["can"]["link"]) == ("aprobada", hasta.isoformat(), True)
    assert cliente.post(f"/api/activos/golden-paths/{r['id']}/vincular", headers=cliente.como("nexpos"),
                        json={"pr_number": 8, "file": "../etc/x.tf"}).status_code == 400
    assert cliente.post(f"/api/activos/golden-paths/{r['id']}/vincular", headers=cliente.como("sspm"),
                        json={"pr_number": 8, "file": "infra/redis.tf"}).status_code == 404
    v = cliente.post(f"/api/activos/golden-paths/{r['id']}/vincular", headers=cliente.como("nexpos"),
                     json={"pr_number": 8, "file": "infra/redis.tf"}).json()
    assert (v["status"], v["pr_number"], v["file_path"]) == ("abierto", 8, "infra/redis.tf")
    with db.session_scope() as s:
        f = s.get(GoldenPathRequest, r["id"])
        s.expunge(f)
    ok, detalle = golden_paths.evaluar(f, "resource x {}", hoy=_hoy())
    assert ok and "fuera de catálogo" in detalle.lower()
    ok, detalle = golden_paths.evaluar(f, "resource x {}", hoy=hasta + timedelta(days=1))
    assert not ok and "venció" in detalle
    with db.session_scope() as s:
        fila = s.get(GoldenPathRequest, r["id"])
        fila.checked_sha, fila.check_ok = "c1", True
    assert stacks.verificar(datetime.now(timezone.utc) + timedelta(days=11))["excepciones"] == 1
    with db.session_scope() as s:
        s.get(GoldenPathRequest, r["id"]).check_ok = False
    assert stacks.verificar(datetime.now(timezone.utc) + timedelta(days=12))["excepciones"] == 0


def test_cola_y_conexion_a_un_stack(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(DEV))
    with db.session_scope() as s:
        s.add(GoldenPathRequest(kind="stack", path="web-api", project="nexpos", name="pagos", status="activo", requested_by="x",
                                repo="acme/nexpos", created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
                                cost_usd=1, reason="api de pagos", manifest=json.dumps({"tier": "S"})))
    g = golden_paths.generar("cola", "nexpos", "cobros", None, 3, "x", "S", "stack:pagos")
    assert g["ok"] and 'queues              = ["cobros"]' in g["code"]
    assert "module.stack_pagos.identity_principal_id" in g["code"] and "module.stack_pagos.resource_group_name" in g["code"]
    assert "Storage Queue Data Contributor" in g["code"] and not golden_paths.revisar_codigo(g["code"], DEV["nexpos"])
    with pytest.raises(golden_paths.PedidoInvalido):
        golden_paths.generar("cola", "nexpos", "cobros", None, 3, "x", "S", "stack:../x")


def test_el_vencimiento_no_se_pone_en_lo_que_no_es_especial(cliente):
    r = cliente.pedir().json()
    resp = cliente.post(f"/api/activos/golden-paths/{r['id']}/aprobar", headers=cliente.como("admin"),
                        json={"until": (date.today() + timedelta(days=5)).isoformat()})
    assert resp.status_code == 400


def test_la_configuracion_desde_terraform_trae_los_opcionales_en_null(monkeypatch):
    """jsonencode de la variable golden_paths manda cada opcional sin valor como null."""
    nulos = {"resource_group": None, "identities": None, "budget_usd": None, "container_app_environment": None, "sql_location": None}
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({"sandbox": {**DEV["nexpos"], **nulos, "repo": "acme/sandbox"}}))
    assert "sandbox" in golden_paths.proyectos()
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({"sandbox": {**DEV["nexpos"], "repo": "acme/sandbox", "identities": ["rm -rf"]}}))
    assert "sandbox" not in golden_paths.proyectos()

