"""Golden paths (fase 8.3): quién puede pedir, qué código sale y qué se envía a GitHub. GitHub nunca se llama de verdad."""

import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core import ajustes, config  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import AuditLog, Base, GoldenPathRequest  # noqa: E402
from app.dominios.activos import golden_paths  # noqa: E402
from app.services import auth, github_app  # noqa: E402

PROYECTOS = {"nexpos": {"repo": "acme/nexpos", "base": "master", "location": "eastus2", "sql_location": "centralus",
                        "container_app_environment": "module.cae.id"},
             "sspm": {"repo": "acme/sspm", "location": "westus2", "branch_prefix": "fix/", "private": True}}
PEDIDO = {"path": "base-de-datos", "project": "nexpos", "name": "orders", "reason": "pedidos en línea"}


class GitHub:
    """Responde como el API de GitHub y anota lo que se le pide."""

    def __init__(self):
        self.llamadas, self.fallar, self.existe, self.privado, self.pr = [], None, False, False, {"state": "open", "head": {"sha": "c1"}}
        self.archivo = None  # contenido en la cabeza del PR; None = el último que se subió

    def __call__(self, metodo, ruta, token, cuerpo=None):
        self.llamadas.append((metodo, ruta, token, cuerpo))
        if self.fallar and (metodo, self.fallar) == (metodo, ruta.split("?")[0]) and metodo in ("POST", "PUT"):
            raise github_app.ErrorGitHub("GitHub respondió 422: no", 422)
        if ruta.endswith("/installation"):
            return {"id": 7}
        if ruta.endswith("/access_tokens"):
            return {"token": "inst"}
        if metodo == "GET" and "/contents/" in ruta and "?ref=c" in ruta:
            if self.archivo == "":
                raise github_app.ErrorGitHub("GitHub respondió 404", 404)
            return {"content": self.archivo and base64.b64encode(self.archivo.encode()).decode() or self.cuerpo("PUT", "/contents/")["content"]}
        if metodo == "GET" and "/contents/" in ruta:
            if self.existe:
                return {"sha": "x"}
            raise github_app.ErrorGitHub("GitHub respondió 404", 404)
        if "/git/ref/heads/" in ruta:
            return {"object": {"sha": "abc"}}
        if metodo in ("PUT", "DELETE"):
            return {"commit": {"sha": "c1"}}
        if "/statuses/" in ruta:
            return {}
        if metodo == "POST" and ruta.endswith("/pulls"):
            return {"number": 5, "html_url": "https://github.com/acme/nexpos/pull/5"}
        return self.pr if "/pulls/" in ruta else {"private": self.privado}

    def cuerpo(self, metodo, fin):
        return next(c for m, r, _, c in self.llamadas if m == metodo and fin in r)

    def checks(self):
        return [(r.rsplit("/", 1)[1], c["state"], c["description"]) for m, r, _, c in self.llamadas if "/statuses/" in r]


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    from app.main import app

    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'g.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(PROYECTOS))
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "clave")
    monkeypatch.setenv("AUTHZ_GROUP_ADMIN", "g-admin")
    monkeypatch.setenv("AUTHZ_AREAS", json.dumps({f"g-{a}": a for a in ("soporte", "plataforma", "finops", "direccion")}))
    monkeypatch.setenv("AUTHZ_TEAMS", json.dumps({f"g-{t}": {"name": t, "projects": [t]} for t in ("nexpos", "sspm")}))
    monkeypatch.setattr(auth, "validate_token", lambda t: {
        "oid": t, "name": t, "preferred_username": f"{t}@x.com", "roles": ["CloudOps.Reader"], "groups": [f"g-{g}" for g in t.split("+")]})
    original = ajustes.seccion
    c_tags = ["Project", "Environment", "Owner"]
    monkeypatch.setattr(ajustes, "seccion", lambda n: {**original(n), "tags_obligatorias": c_tags} if n == "gobierno" else original(n))
    monkeypatch.setattr(github_app.jwt, "encode", lambda *a, **k: "firma")
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    c = TestClient(app)
    c.github, c.tags = GitHub(), c_tags
    monkeypatch.setattr(github_app, "_pedir", c.github)
    c.como = lambda quien: {"Authorization": f"Bearer {quien}"}
    c.pedir = lambda quien="nexpos", **k: c.post("/api/activos/golden-paths", headers=c.como(quien), json={**PEDIDO, **k})
    c.aprobar = lambda id_, comentario=None: c.post(f"/api/activos/golden-paths/{id_}/aprobar", headers=c.como("admin"), json={"comment": comentario})

    def aprobado(quien="nexpos", **k):
        """Pide y, si queda en revisión, la aprueba el administrador: así sale el PR (fase 9.1)."""
        r = c.pedir(quien, **k)
        return c.aprobar(r.json()["id"]) if r.status_code == 201 and r.json()["status"] == "en_revision" else r

    c.aprobado = aprobado
    yield c
    db.reset_engine()


def test_un_equipo_pide_una_base_y_el_pr_sale_con_lo_justo(cliente):
    r = cliente.pedir()
    assert r.status_code == 201 and r.json()["status"] == "en_revision" and cliente.github.llamadas == []  # nada sale sin aprobar
    r = cliente.aprobar(r.json()["id"])
    assert r.status_code == 200 and r.json()["status"] == "abierto" and r.json()["pr_number"] == 5
    # El token de la instalación solo alcanza ese repositorio y esos permisos.
    assert cliente.github.cuerpo("POST", "/access_tokens") == {
        "repositories": ["nexpos"], "permissions": {"contents": "write", "pull_requests": "write"}}
    archivo, pr = cliente.github.cuerpo("PUT", "/contents/"), cliente.github.cuerpo("POST", "/pulls")
    codigo = base64.b64decode(archivo["content"]).decode()
    assert pr["base"] == "master" and pr["head"] == archivo["branch"] == "feature/golden-path-1-db-orders"
    assert any(r == "/repos/acme/nexpos/contents/infra/terraform/gp_db_orders.tf" for m, r, *_ in cliente.github.llamadas if m == "PUT")
    assert codigo.count("?ref=v0.5.0") == 3 and 'location    = "centralus"' in codigo and "owner       = var.owner" in codigo
    # Repositorio público: ni quién ni por qué.
    for publicado in (codigo, json.dumps(pr), archivo["message"]):
        assert "@" not in publicado and "pedidos en línea" not in publicado
    assert not any("merge" in r for _, r, *_ in cliente.github.llamadas)
    with db.session_scope() as s:
        a = s.query(AuditLog).filter(AuditLog.action == "solicitud.crear").one()
        assert (a.actor, a.outcome, a.detail["motivo"]) == ("nexpos@x.com", "ok", "pedidos en línea")


def test_en_un_repositorio_privado_el_dueno_es_quien_pide_y_si_resulta_publico_no_se_escribe(cliente):
    r = cliente.aprobado("sspm", project="sspm").json()
    assert r["status"] == "error" and "no lo es" in r["error"]
    assert not [m for m, ruta, *_ in cliente.github.llamadas if m in ("PUT", "POST") and "access_tokens" not in ruta]
    cliente.github.privado = True
    assert cliente.aprobado("sspm", project="sspm").json()["status"] == "abierto"
    assert 'owner       = "sspm@x.com"' in base64.b64decode(cliente.github.cuerpo("PUT", "/contents/")["content"]).decode()
    assert cliente.github.cuerpo("POST", "/pulls")["head"].startswith("fix/golden-path-")


def test_quien_puede_pedir_y_que_solicitudes_ve(cliente):
    esperado = {"nexpos": 201, "sspm": 403, "soporte": 403, "finops": 403, "direccion": 403, "nadie": 403, "plataforma": 201, "admin": 201,
                "soporte+nexpos": 400}  # su equipo sí puede; aquí choca con el tope de solicitudes
    for i, (quien, estado) in enumerate(esperado.items()):
        assert cliente.pedir(quien, name=f"base{i}").status_code == estado, quien
        vista = cliente.get("/api/activos/golden-paths/vista", headers=cliente.como(quien), params={**PEDIDO, "name": "otra"})
        assert vista.status_code == (200 if estado != 403 else 403), quien
    ver = lambda quien: cliente.get("/api/activos/golden-paths", headers=cliente.como(quien)).json()  # noqa: E731
    assert len(ver("nexpos")["items"]) == 3 and [p["id"] for p in ver("nexpos")["projects"]] == ["nexpos"]
    assert ver("sspm")["items"] == [] and [p["id"] for p in ver("sspm")["projects"]] == ["sspm"]
    assert len(ver("admin")["projects"]) == 2 and ver("soporte")["projects"] == [] and len(ver("soporte")["items"]) == 3
    r = cliente.post("/api/activos/golden-paths", headers={**cliente.como("admin"), "X-Ver-Como": "equipo:nexpos"}, json=PEDIDO)
    assert r.status_code == 403  # "Ver como" no pide


@pytest.mark.parametrize("cambio", [
    {"name": 'a"}'}, {"name": "${var.x}"}, {"name": "../x"}, {"name": "Orders"}, {"name": "ab"}, {"name": "abcdefghijk"}, {"name": "orders\n"},
    {"path": "otra"}, {"path": "almacenamiento"}, {"path": "almacenamiento", "size_gb": 7},
])
def test_nada_de_lo_que_se_escribe_llega_al_codigo_sin_validar(cliente, cambio):
    assert cliente.pedir(**cambio).status_code == 400 and cliente.github.llamadas == []


def test_topes_repetidos_y_guardrails(cliente):
    assert cliente.pedir().status_code == 201
    assert "en curso con ese nombre" in cliente.pedir().json()["detail"]
    assert cliente.pedir(path="almacenamiento", size_gb=50).json()["cost_usd"] == 1.0
    assert cliente.pedir(name="base2").status_code == 201
    assert "3 solicitudes" in cliente.pedir(name="base3").json()["detail"]
    cliente.tags.append("DataClass")
    antes = len(cliente.github.llamadas)
    r = cliente.pedir("plataforma", project="sspm")
    assert r.status_code == 400 and "DataClass" in r.json()["detail"] and len(cliente.github.llamadas) == antes


def test_un_fallo_de_github_queda_en_la_solicitud_y_no_deja_rama(cliente):
    cliente.github.fallar = "/repos/acme/nexpos/pulls"
    r = cliente.aprobado()
    assert r.status_code == 200 and r.json()["status"] == "error" and "422" in r.json()["error"]
    assert ("DELETE", "/repos/acme/nexpos/git/refs/heads/feature/golden-path-1-db-orders") in [(m, r) for m, r, *_ in cliente.github.llamadas]
    cliente.github.fallar, cliente.github.existe = None, True
    assert "Ya existe" in cliente.aprobado().json()["error"]
    cliente.github.existe = False
    assert cliente.aprobado().json()["status"] == "abierto"  # un intento fallido no ocupa el nombre


def test_el_estado_del_pr_se_actualiza_sin_preguntar_de_mas(cliente):
    cliente.aprobado()
    cliente.github.pr = {"state": "closed", "merged_at": "2026-12-02T00:00:00Z"}
    ver = lambda: cliente.get("/api/activos/golden-paths", headers=cliente.como("nexpos")).json()["items"][0]["status"]  # noqa: E731
    assert ver() == "abierto"  # recién mirado
    golden_paths.actualizar(datetime.now(timezone.utc) + timedelta(minutes=3))
    assert ver() == "fusionado"


def test_sin_app_o_con_configuracion_peligrosa_no_se_ofrece(cliente, monkeypatch):
    malos = {"repo": "acme/x/../y", "location": 'a"b'}, {"repo": "acme/x", "location": "eastus2", "base": "a b"}, {"repo": "acme/x"}, "x"
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({**{f"p{i}": m for i, m in enumerate(malos)}, "Mal": PROYECTOS["nexpos"]}))
    assert golden_paths.proyectos() == {}
    monkeypatch.setenv("GOLDEN_PATHS", "{no")
    assert golden_paths.proyectos() == {}
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(PROYECTOS))
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "")
    assert cliente.pedir().status_code == 503
    assert cliente.get("/api/activos/golden-paths", headers=cliente.como("nexpos")).json()["configured"] is False
    with db.session_scope() as s:
        assert s.query(GoldenPathRequest).count() == 0


def test_la_clave_invalida_no_filtra_detalles(monkeypatch):
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY", "no-es-una-clave")
    with pytest.raises(github_app.ErrorGitHub) as e:
        github_app.revisar_pr("acme/x", 1, "x.tf")
    assert "no-es-una-clave" not in str(e.value)


@pytest.mark.parametrize("camino,gb", [("base-de-datos", None), ("almacenamiento", 10), ("secretos", None), ("servicio", None)])
def test_lo_generado_cumple_los_guardrails_que_corren_en_el_pr(cliente, camino, gb):
    g = golden_paths.generar(camino, "nexpos", "orders", gb, 1, "ana@x.com")
    assert g["ok"] and golden_paths.revisar_codigo(g["code"], golden_paths.proyectos()["nexpos"]) == []
    assert g["code"].count("?ref=v0.5.0") == g["code"].count("source =")


def test_secretos_y_servicio(cliente):
    kv = golden_paths.generar("secretos", "nexpos", "pagos", None, 1, "ana@x.com")
    assert kv["file"].endswith("gp_kv_pagos.tf") and '"Key Vault Secrets User"' in kv["code"]
    assert "tenant_id           = data.azurerm_client_config.current.tenant_id" in kv["code"]
    ca = golden_paths.generar("servicio", "nexpos", "pagos", None, 1, "ana@x.com")
    assert "container_app_environment_id = module.cae.id" in ca["code"] and "target_port = 80" in ca["code"]
    assert ca["guardrails"][-1]["detail"] == "25 de 32 caracteres"  # ca-nexpos-prod-eus2-pagos
    # Sin entorno de Container Apps, el servicio no se ofrece ni se puede pedir.
    ver = cliente.get("/api/activos/golden-paths", headers=cliente.como("admin")).json()["projects"]
    assert {p["id"]: "servicio" in p["paths"] for p in ver} == {"nexpos": True, "sspm": False}
    assert "Container Apps" in cliente.pedir("plataforma", project="sspm", path="servicio").json()["detail"]
    assert cliente.aprobado(path="servicio", name="pagos").json()["status"] == "abierto"


def test_el_check_del_pr_revisa_el_archivo_cada_vez_que_cambia(cliente):
    luego = lambda m: datetime.now(timezone.utc) + timedelta(minutes=m)  # noqa: E731
    cliente.aprobado(path="almacenamiento", size_gb=10)
    assert cliente.github.checks() == [("c1", "success", "Código generado por la plataforma: cumple los guardrails")]
    golden_paths.actualizar(luego(3))
    assert len(cliente.github.checks()) == 1  # la misma cabeza no se revisa dos veces

    original = base64.b64decode(cliente.github.cuerpo("PUT", "/contents/")["content"]).decode()
    cliente.github.pr = {"state": "open", "head": {"sha": "c2"}}
    cliente.github.archivo = original.replace('"eastus2"', '"westeurope"').replace("blob_soft_delete_days = 7\n", "blob_soft_delete_days = 7\n  shared_access_key_enabled = true\n", 1)
    golden_paths.actualizar(luego(6))
    sha, estado, detalle = cliente.github.checks()[-1]
    assert (sha, estado) == ("c2", "failure") and "westeurope" in detalle and "claves compartidas" in detalle
    item = cliente.get("/api/activos/golden-paths", headers=cliente.como("nexpos")).json()["items"][0]
    assert item["check_ok"] is False and "westeurope" in item["check_detail"]

    cliente.github.pr = {"state": "open", "head": {"sha": "c3"}}
    cliente.github.archivo = original.replace('resource_group_name = module.rg.name', 'resource_group_name = "otro"') + \
        'resource "azurerm_storage_account" "x" {}\n'
    golden_paths.actualizar(luego(9))
    assert cliente.github.checks()[-1][1:] == ("failure", "No cumple: solo módulos, salidas y asignaciones de rol: nada de otros resource, data, provider ni terraform")

    cliente.github.pr = {"state": "open", "head": {"sha": "c4"}}
    cliente.github.archivo = original.replace("# Solicitud", "# Revisado. Solicitud")
    golden_paths.actualizar(luego(12))
    assert cliente.github.checks()[-1][1:] == ("success", "Editado y cumple los guardrails")

    cliente.github.pr = {"state": "open", "head": {"sha": "c5"}}
    cliente.github.archivo = ""
    golden_paths.actualizar(luego(15))
    assert cliente.github.checks()[-1][1:] == ("failure", "Se borró el archivo del golden path")


def test_sin_permiso_de_checks_el_pr_se_abre_igual(cliente):
    cliente.github.fallar = "/repos/acme/nexpos/statuses/c1"
    r = cliente.aprobado().json()
    assert r["status"] == "abierto" and r["check_ok"] is None


def test_el_entorno_de_container_apps_tambien_va_al_codigo_validado(monkeypatch):
    for malo in ("module.cae.id }", "var.x", 'module.cae.id"\nresource', "module.cae"):
        monkeypatch.setenv("GOLDEN_PATHS", json.dumps({"nexpos": {**PROYECTOS["nexpos"], "container_app_environment": malo}}))
        assert golden_paths.proyectos() == {}, malo


# ---------------------------------------------------------------- flujo de solicitudes (fase 9.1)

def test_el_flujo_completo_queda_en_la_linea_de_tiempo(cliente, monkeypatch):
    from app.core import avisos

    avisados = []
    monkeypatch.setenv("NOTIFY_WEBHOOK_URL", "https://hooks.slack.com/x")
    monkeypatch.setattr(avisos, "publicar", lambda url, m, **k: avisados.append(m["titulo"]) or "enviado")
    admin, equipo = cliente.como("admin"), cliente.como("nexpos")
    pendientes = lambda h: [p["title"] for p in cliente.get("/api/inicio/pendientes", headers=h).json()["items"] if p["type"] == "solicitud"]  # noqa: E731
    accion = lambda id_, a, h, **body: cliente.post(f"/api/activos/golden-paths/{id_}/{a}", headers=h, json=body)  # noqa: E731

    id_ = cliente.pedir().json()["id"]
    assert avisados == [f"Solicitud #{id_} espera tu revisión"] and pendientes(admin) == [f"Solicitud #{id_}: Base de datos SQL orders en nexpos"]
    # Decide solo el administrador; rechazar o pedir cambios exige decir por qué.
    assert accion(id_, "aprobar", equipo).status_code == 403 and accion(id_, "aprobar", cliente.como("plataforma")).status_code == 403
    assert accion(id_, "cambios", admin).status_code == 400
    assert accion(id_, "cambios", admin, comment="Usa un nombre que diga para qué es").json()["status"] == "cambios_pedidos"
    assert pendientes(equipo) == [f"Solicitud #{id_}: plataforma pide cambios"] and pendientes(admin) == []
    assert accion(id_, "aprobar", admin).status_code == 400  # ya no está en revisión
    assert accion(id_, "comentar", equipo, comment="¿Sirve 'pedidos'?").status_code == 200
    r = accion(id_, "reenviar", equipo, name="pedidos", comment="Cambiado a pedidos").json()
    assert (r["status"], r["name"]) == ("en_revision", "pedidos")
    r = accion(id_, "aprobar", admin, comment="Adelante").json()
    assert r["status"] == "abierto" and r["decided_by"] == "admin@x.com" and r["can"]["decide"] is False
    assert [(e["event"], e["actor"], e["to"]) for e in r["events"]] == [
        ("creada", "nexpos@x.com", "en_revision"), ("cambios_pedidos", "admin@x.com", "cambios_pedidos"),
        ("comentario", "nexpos@x.com", None), ("reenviada", "nexpos@x.com", "en_revision"),
        ("aprobada", "admin@x.com", "aprobada"), ("pr_abierto", "política de plataforma", "abierto")]
    assert r["events"][1]["comment"] == "Usa un nombre que diga para qué es"
    assert f"Solicitud #{id_}: PR abierto" in avisados
    with db.session_scope() as s:
        acciones = [a.action for a in s.query(AuditLog).filter(AuditLog.action.like("solicitud.%")).order_by(AuditLog.id)]
    assert acciones == ["solicitud.crear", "solicitud.cambios", "solicitud.comentar", "solicitud.reenviar", "solicitud.aprobar"]


def test_otro_equipo_no_ve_ni_comenta_y_rechazar_o_cancelar_cierra(cliente):
    id_ = cliente.pedir().json()["id"]
    otro = cliente.como("sspm")
    assert cliente.get(f"/api/activos/golden-paths/{id_}", headers=otro).status_code == 404
    assert cliente.post(f"/api/activos/golden-paths/{id_}/comentar", headers=otro, json={"comment": "hola"}).status_code == 404
    assert cliente.post(f"/api/activos/golden-paths/{id_}/rechazar", headers=cliente.como("admin"), json={"comment": "No hace falta"}).json()["status"] == "rechazada"
    assert cliente.post(f"/api/activos/golden-paths/{id_}/cancelar", headers=cliente.como("nexpos"), json={}).status_code == 400
    id2 = cliente.pedir(name="otra").json()["id"]
    assert cliente.post(f"/api/activos/golden-paths/{id2}/cancelar", headers=cliente.como("nexpos"), json={"comment": "ya no"}).json()["status"] == "cancelada"
    assert cliente.github.llamadas == []


def test_dev_y_lo_del_administrador_se_aprueban_por_politica(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({**PROYECTOS, "nexpos": {**PROYECTOS["nexpos"], "environment": "dev"}}))
    r = cliente.pedir().json()
    assert (r["status"], r["auto_approved"], r["decided_by"]) == ("abierto", True, "política de plataforma")
    assert "Entorno dev" in next(e["comment"] for e in r["events"] if e["event"] == "aprobada")
    # Una especial nunca se aprueba sola en dev; lo que pide el administrador, sí (nadie más podría aprobarlo).
    assert cliente.pedir(kind="especial", path=None, name="redis-cache", cost_usd=15).json()["status"] == "en_revision"
    assert cliente.aprobado("admin", project="sspm", name="admdb").json()["auto_approved"] is True


def test_una_especial_se_aprueba_sin_pr_y_un_pr_fallido_se_reintenta(cliente):
    sin_costo = cliente.pedir(kind="especial", path=None, name="redis-cache")
    assert sin_costo.status_code == 400 and "costo" in sin_costo.json()["detail"]
    r = cliente.pedir(kind="especial", path=None, name="redis-cache", cost_usd=15, reason="caché de sesiones del POS").json()
    assert (r["kind"], r["status"], r["label"]) == ("especial", "en_revision", "Especial: redis-cache")
    r = cliente.aprobar(r["id"], "Como excepción hasta que exista el módulo").json()
    assert r["status"] == "aprobada" and cliente.github.llamadas == []

    cliente.github.fallar = "/repos/acme/nexpos/pulls"
    r = cliente.aprobado(name="base2").json()
    assert r["status"] == "error" and any("no se pudo abrir" in p["title"] for p in
                                          cliente.get("/api/inicio/pendientes", headers=cliente.como("admin")).json()["items"])
    cliente.github.fallar = None
    r = cliente.post(f"/api/activos/golden-paths/{r['id']}/reintentar", headers=cliente.como("admin"), json={}).json()
    assert r["status"] == "abierto" and [e["event"] for e in r["events"]][-2:] == ["reintento", "pr_abierto"]


def test_un_proyecto_en_azure_devops_recibe_su_pr_alli(cliente, monkeypatch):
    """Plan 15, A6: el mismo flujo; el formato org/proyecto/repo elige Azure DevOps."""
    from app.services import azure_devops
    from tests.unit.test_azure_devops import AdoFalso

    ado = AdoFalso()
    monkeypatch.setattr(azure_devops.requests, "request", ado)
    monkeypatch.setattr(azure_devops, "_token", lambda: "t")
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({**PROYECTOS, "pos": {"repo": "contoso/Plataforma/pos-infra", "location": "eastus2"}}))
    r = cliente.aprobado("admin", project="pos", name="ventas").json()
    assert r["status"] == "abierto" and r["pr_url"].endswith("/_git/pos-infra/pullrequest/42") and r["check_ok"] is True
    assert cliente.github.llamadas == []  # GitHub no se toca
    assert any(u.endswith("/commits/c1/statuses") for _, u, *_ in ado.llamadas)


def test_asistente_niveles_conexion_y_validaciones(cliente, monkeypatch):
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps({**PROYECTOS, "nexpos": {**PROYECTOS["nexpos"], "environment": "dev"}}))
    vista = lambda **k: cliente.get("/api/activos/golden-paths/vista", headers=cliente.como("nexpos"),  # noqa: E731
                                    params={"path": "almacenamiento", "project": "nexpos", "name": "fotos", "size_gb": 100, **k})
    # El nivel cambia el módulo y el costo; la vista dice qué se crea, quién aprueba y cómo usarlo.
    m = vista(tier="M").json()
    assert 'replication_type      = "ZRS"' in m["code"] and "versioning_enabled    = true" in m["code"] and m["cost_usd"] == 2.5
    assert m["approval"]["auto"] is False and m["resources"][0]["tipo"] == "Cuenta de storage"
    assert "DefaultAzureCredential" in m["usage"]["ejemplos"]["Python"]
    s = vista().json()
    assert s["ok"] and s["approval"]["auto"] is True and s["cost_usd"] == 2.0
    # Política por entorno: L no se pide en dev; un nivel inventado es un error.
    l_dev = vista(tier="L").json()
    assert not l_dev["ok"] and "En dev se piden S, M" in next(g["detail"] for g in l_dev["guardrails"] if not g["ok"])
    assert vista(tier="X").status_code == 400
    # Conexión: solo a un servicio pedido en el proyecto; con él, el PR lleva la asignación del rol de datos.
    sin = vista(connection="pagos").json()
    assert not sin["ok"] and "No hay un servicio o stack pagos" in next(g["detail"] for g in sin["guardrails"] if not g["ok"])
    assert cliente.aprobado(path="servicio", name="pagos").json()["status"] == "abierto"
    con = vista(connection="pagos").json()
    assert con["ok"] and "principal_id         = module.ca_pagos_identity.principal_id" in con["code"]
    assert 'role_definition_name = "Storage Blob Data Contributor"' in con["code"]
    assert vista(connection="pagos; rm").status_code == 400
    # El nombre ya en curso se avisa antes de enviar.
    ocupado = cliente.get("/api/activos/golden-paths/vista", headers=cliente.como("nexpos"),
                          params={"path": "servicio", "project": "nexpos", "name": "pagos"}).json()
    assert not ocupado["ok"] and "en curso" in ocupado["guardrails"][-1]["detail"]
    # Al enviar: M en dev va a revisión, guarda nivel y conexión; su detalle trae la guía de uso.
    r = cliente.pedir(path="almacenamiento", name="fotos", size_gb=100, tier="M", connection="pagos").json()
    assert (r["status"], r["tier"], r["connection"]) == ("en_revision", "M", "pagos") and r["usage"]["salidas"] == ["st_fotos_blob_endpoint"]
    assert cliente.pedir(path="almacenamiento", name="otro", size_gb=10, tier="L").status_code == 400
    # Un L (en prod) exige justificarlo.
    monkeypatch.setenv("GOLDEN_PATHS", json.dumps(PROYECTOS))
    corto = cliente.pedir(path="almacenamiento", name="grande", size_gb=100, tier="L", reason="lo necesito")
    assert corto.status_code == 400 and "nivel L" in corto.json()["detail"]
    largo = cliente.pedir(path="almacenamiento", name="grande", size_gb=100, tier="L",
                          reason="Respaldo de facturas con copia en otra región por requisito de auditoría fiscal")
    assert largo.status_code == 201 and largo.json()["cost_usd"] == 4.5


def test_el_check_acepta_solo_asignaciones_de_roles_de_datos():
    p = {"location": "eastus2", "sql_location": "eastus2"}
    ok = 'resource "azurerm_role_assignment" "x" {\n  role_definition_name = "Storage Blob Data Reader"\n}\n'
    assert golden_paths.revisar_codigo(ok, p) == []
    assert "rol no permitido: Owner" in golden_paths.revisar_codigo(ok.replace("Storage Blob Data Reader", "Owner"), p)[0]
    assert "nada de otros resource" in golden_paths.revisar_codigo('resource "azurerm_storage_account" "x" {\n}\n', p)[0]
