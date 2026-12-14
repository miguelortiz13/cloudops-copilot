"""
Acceso por área y alcance por equipo (fase 8.1): ningún equipo ve datos de otro por ninguna vía (API, chat, MCP), lo
no clasificado se rechaza, y el administrador queda fuera de los filtros.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import llm  # noqa: E402
from app.ai import herramientas  # noqa: E402
from app.core import acceso, config, deps  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Account, AuditLog, Base, ControlException, CostEvent, Finding, Incident, Resource, Rule  # noqa: E402
from app.dominios.activos import catalogo  # noqa: E402
from app.dominios.plataforma import accesos, mcp  # noqa: E402
from app.readmodel import cache  # noqa: E402
from app.services import auth  # noqa: E402

AHORA = datetime.now(timezone.utc)
CL = "kubernetes:cluster/lab"
ADMIN = "00000000-0000-0000-0000-0000000000ad"
GRUPOS = {"nexpos": "g-nexpos", "sspm": "g-sspm", **{a: f"g-{a}" for a in acceso.AREAS}}
# Cualquier cosa de otro equipo lleva esta marca: no puede aparecer en ninguna respuesta de nexpos.
AJENO = "AJENO"


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    from app.main import app

    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'a.db'}")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setenv("AUTHZ_GROUP_ADMIN", ADMIN)
    monkeypatch.setenv("AUTHZ_AREAS", json.dumps({f"G-{a}": a for a in acceso.AREAS}))
    monkeypatch.setenv("AUTHZ_TEAMS", json.dumps({
        "g-nexpos": {"name": "nexpos", "projects": ["Nexpos"], "namespaces": ["lab/nexpos"]},
        "g-sspm": {"name": "sspm", "projects": ["sspm"]}}))
    monkeypatch.setattr(auth, "validate_token", lambda t: {
        "oid": t, "name": t, "preferred_username": f"{t}@x", "roles": ["CloudOps.Reader"],  # asignado a la app, como en producción
        "groups": [ADMIN] if t == "admin" else [GRUPOS[g] for g in t.split("+") if g in GRUPOS]})
    for modulo in (cache,):
        getattr(modulo, "reiniciar", getattr(modulo, "limpiar", lambda: None))()
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    rec = lambda uid, nombre, proyecto, cuenta="azure:sub/1", prov="azure", grupo=None: Resource(  # noqa: E731
        uid=uid, provider=prov, account_uid=cuenta, name=nombre, native_type="x", tags={"project": proyecto} if proyecto else {},
        group_name=grupo, first_seen=AHORA, last_seen=AHORA)
    inc = lambda id_, titulo, *espacios: Incident(  # noqa: E731
        id=id_, key=f"k{id_}", source="alertmanager", cluster="lab", title=titulo, severity="critica", status="abierto",
        alerts=[{"name": titulo, "labels": {"namespace": e}} for e in espacios], opened_at=AHORA, last_alert_at=AHORA, diagnosis_tools=[])
    with db.session_scope() as s:
        s.add_all([Account(uid="azure:sub/1", provider="azure", native_id="1", name="sub-nexpos", first_seen=AHORA, last_seen=AHORA),
                   Account(uid="azure:sub/2", provider="azure", native_id="2", name=f"{AJENO}-sub", first_seen=AHORA, last_seen=AHORA),
                   Account(uid=CL, provider="kubernetes", native_id="lab", name="lab", first_seen=AHORA, last_seen=AHORA),
                   Rule(id="r", capability="secops", title="Regla", severity_default="alta")])
        s.flush()
        s.add_all([rec("azure:n", "stnexpos", "nexpos"), rec("azure:s", f"{AJENO}-sspm", "sspm", "azure:sub/2"),
                   rec("azure:x", f"{AJENO}-sin-dueno", None), rec("k8s:n", "pos", None, CL, "kubernetes", "nexpos"),
                   rec("k8s:o", f"{AJENO}-k8s", "nexpos", CL, "kubernetes", "otro")])  # en k8s manda el namespace, no la tag
        s.flush()
        s.add_all([Finding(id=n, rule_id="r", resource_uid=u, account_uid="azure:sub/1", severity="critica", first_seen=AHORA,
                           last_seen=AHORA, owner=f"{d}@x", details={"name": u if u != "azure:n" else "ok"})
                   for n, u, d in [(1, "azure:n", "nexpos"), (2, "azure:s", "nexpos"), (3, "azure:x", "sspm")]])
        s.add_all([inc(1, "PosCaido", "nexpos"), inc(2, f"{AJENO}-inc", "otro"), inc(3, f"{AJENO}-mezcla", "nexpos", "otro"),
                   inc(4, f"{AJENO}-sin-alertas")])
        s.add(CostEvent(key="c", kind="presupuesto", provider="azure", amount=1, title=f"{AJENO}-costo", opened_at=AHORA, updated_at=AHORA))
        s.add(ControlException(framework="cis", control=f"{AJENO}-exc", justification="x", created_by="x", created_at=AHORA, until=AHORA.date()))
    catalogo.guardar({"name": "Nexpos", "project": "nexpos", "owner": "nexpos@x"}, "admin")
    catalogo.guardar({"name": f"{AJENO} mixto", "project": "nexpos", "cluster": "lab", "namespace": "otro"}, "admin")
    catalogo.guardar({"name": f"{AJENO} sspm", "project": "sspm"}, "admin")
    app.dependency_overrides[deps.services] = lambda: SimpleNamespace(
        azure=SimpleNamespace(azure_credentials=None, azure_connected=True), agent=SimpleNamespace(ask=lambda *a, **k: 1 / 0))
    c = TestClient(app)
    c.como = lambda quien: {"Authorization": f"Bearer {quien}"}
    yield c
    app.dependency_overrides.clear()
    accesos._olvidar()
    llm.reiniciar(None)
    db.reset_engine()


def rutas():
    from app.main import app
    return [(m.upper(), r.replace("{incidente_id}", "1").replace("{finding_id}", "1").replace("{slug}", "nexpos"))
            for r, ms in app.openapi()["paths"].items() for m in ms if r not in auth.PUBLIC_PATHS]


def test_toda_ruta_esta_clasificada_y_lo_que_no_se_rechaza():
    import re
    concretas = [(m, re.sub(r"\{[^}]+\}", "1", r)) for m, r in rutas()]
    assert [x for x in concretas if acceso.regla(*x) is None] == []
    plataforma = acceso.de_perfil("area:plataforma")
    for ruta in ("/api/nueva", "/api/findings/", "//api/findings", "/api/Findings", "/api/inicio", "/api/me/x"):
        assert acceso.decidir(plataforma, "GET", ruta) is None, ruta


def test_el_administrador_ve_todo_como_siempre(cliente):
    h = cliente.como("admin")
    me = cliente.get("/api/me", headers=h).json()
    assert me["role"] == "administrador" and me["access"]["limited"] is False
    assert len(cliente.get("/api/findings", headers=h).json()["items"]) == 3
    assert len(cliente.get("/api/incidents", headers=h).json()["items"]) == 4
    assert len(cliente.get("/api/activos/servicios", headers=h).json()["items"]) == 3
    assert cliente.get("/api/admin/audit", headers=h).status_code == 200
    assert any(AJENO in p["title"] for p in cliente.get("/api/inicio/pendientes", headers=h).json()["items"])


def test_sin_perfil_solo_sabe_quien_es(cliente):
    h = cliente.como("nadie")
    assert cliente.get("/api/me", headers=h).json()["access"] == {"limited": True, "domains": {}, "sections": {}, "profiles": [], "teams": []}
    abiertas = [x for x in rutas() if cliente.request(*x, headers=h, json={}).status_code != 403]
    assert sorted(abiertas) == [("GET", "/api/accesos"), ("GET", "/api/accesos/revision"), ("GET", "/api/me"),
                                ("POST", "/api/accesos"), ("POST", "/api/accesos/revision")]  # pedir acceso y la revisión, sí


def test_un_equipo_solo_alcanza_sus_rutas_y_en_ninguna_ve_lo_ajeno(cliente):
    h = cliente.como("nexpos")
    permitidas = set()
    for m, r in rutas():
        resp = cliente.request(m, r, headers=h, params={"uid": "azure:n"} if r.endswith("ficha") else None, json={} if m != "GET" else None)
        if resp.status_code != 403:
            permitidas.add((m, r))
            assert AJENO not in resp.text, (m, r)
    assert permitidas == {
        ("GET", "/api/me"), ("GET", "/api/accounts"), ("GET", "/api/inicio/pendientes"), ("POST", "/api/inicio/pendientes/priorizar"),
        ("GET", "/api/activos/recursos"), ("GET", "/api/activos/ficha"), ("POST", "/api/activos/ficha/explicacion"),
        ("GET", "/api/activos/golden-paths"), ("GET", "/api/activos/golden-paths/vista"), ("POST", "/api/activos/golden-paths"), ("POST", "/api/activos/golden-paths/vista-stack"),
        ("GET", "/api/activos/servicios"), ("GET", "/api/activos/servicios/nexpos"), ("GET", "/api/activos/productos"), ("GET", "/api/findings"),
        ("GET", "/api/findings/1/events"), ("GET", "/api/incidents"), ("GET", "/api/incidents/1"), ("GET", "/api/incidents/stats"),
        ("POST", "/api/chat"), ("GET", "/api/accesos"), ("POST", "/api/accesos"),
        ("GET", "/api/accesos/revision"), ("POST", "/api/accesos/revision")}


def test_un_equipo_ve_lo_suyo_y_lo_ajeno_responde_como_si_no_existiera(cliente):
    h = cliente.como("nexpos")
    ver = lambda ruta, **p: cliente.get(ruta, headers=h, params=p)  # noqa: E731
    assert {r["name"] for r in ver("/api/activos/recursos").json()["items"]} == {"stnexpos", "pos"}
    assert [c["name"] for c in ver("/api/accounts").json()["accounts"]] == ["sub-nexpos", "lab"] or \
        {c["name"] for c in ver("/api/accounts").json()["accounts"]} == {"sub-nexpos", "lab"}
    assert [x["slug"] for x in ver("/api/activos/servicios").json()["items"]] == ["nexpos"]
    assert ver("/api/activos/servicios").json()["suggested"] == []
    assert [x["id"] for x in ver("/api/findings").json()["items"]] == [1]
    assert [x["id"] for x in ver("/api/incidents").json()["items"]] == [1] and ver("/api/incidents/stats").json()["total"] == 1
    assert {(p["type"], p["link"]) for p in ver("/api/inicio/pendientes").json()["items"]} == {
        ("incidente", "#/operacion/incidentes/1"), ("hallazgo", "#/riesgo/hallazgos")}  # el hallazgo 2 es suyo de nombre, pero ajeno
    for ruta, p in [("/api/activos/ficha", {"uid": "azure:s"}), ("/api/activos/ficha", {"uid": "azure:no-existe"}), ("/api/findings/2/events", {}),
                    ("/api/incidents/2", {}), ("/api/incidents/3", {}), ("/api/activos/servicios/ajeno-mixto", {})]:
        assert ver(ruta, **p).status_code == 404, ruta
    assert {x["name"] for x in cliente.get("/api/activos/recursos", headers=cliente.como("sspm")).json()["items"]} == {f"{AJENO}-sspm"}
    assert {x["name"] for x in cliente.get("/api/activos/recursos", headers=cliente.como("nexpos+sspm")).json()["items"]} == {
        "stnexpos", "pos", f"{AJENO}-sspm"}  # dos equipos: se suman


def test_cada_area_entra_a_sus_dominios_con_su_nivel(cliente):
    estado = lambda quien, m, r, **kw: cliente.request(m, r, headers=cliente.como(quien), **kw).status_code  # noqa: E731
    cerrar = {"json": {"status": "reconocido"}}
    assert estado("soporte", "POST", "/api/incidents/2/status", **cerrar) == 200
    assert estado("seguridad", "POST", "/api/incidents/2/status", **cerrar) == 403  # solo ve operación
    assert estado("seguridad", "POST", "/api/findings/2/status", json={"status": "asumido"}) == 200
    assert estado("soporte", "POST", "/api/findings/2/status", json={"status": "asumido"}) == 403
    assert estado("finops", "GET", "/api/findings") == 403 and estado("finops", "GET", "/api/costos/alertas") == 200
    assert estado("direccion", "GET", "/api/activos/recursos") == 403 and estado("direccion", "GET", "/api/incidents") == 200
    assert estado("seguridad", "GET", "/api/admin/audit") == 200 and estado("soporte", "GET", "/api/admin/audit") == 403
    assert estado("seguridad", "GET", "/api/admin/database") == 403 and estado("plataforma", "GET", "/api/admin/database") == 200
    # Aprobar excepciones es de cumplimiento; emitir tokens (dar acceso), solo del administrador.
    excepcion = {"json": {"framework": "x", "control": "y", "justification": "z", "until": "2099-01-01"}}
    assert estado("seguridad", "POST", "/api/riesgo/excepciones", **excepcion) == 403
    assert estado("cumplimiento", "POST", "/api/riesgo/excepciones", **excepcion) == 400  # entra; el control no existe
    assert estado("plataforma", "POST", "/api/ia/mcp/tokens", json={"nombre": "x"}) == 403
    assert estado("admin", "POST", "/api/ia/mcp/tokens", json={"nombre": "x"}) == 201


def test_pendientes_cambios_y_reporte_solo_traen_los_dominios_del_perfil(cliente):
    tipos = lambda quien: {p["type"] for p in cliente.get("/api/inicio/pendientes", headers=cliente.como(quien)).json()["items"]}  # noqa: E731
    assert tipos("finops") == {"costo"} and "costo" not in tipos("seguridad")
    c = cliente.get("/api/inicio/cambios", headers=cliente.como("finops")).json()
    assert c["incidents"] == {"new": 0, "resolved": 0, "latest": []} and c["resources"]["new"] == 5
    r = lambda quien, **p: cliente.get("/api/reports/monthly", headers=cliente.como(quien), params={"month": "2026-10", **p})  # noqa: E731
    assert b"(Costos)" in r("finops").content and b"(Seguridad)" not in r("finops").content
    assert r("finops", bloques="seguridad").status_code == 403 and r("soporte").status_code == 403


def test_el_panel_sabe_que_mostrar_a_cada_perfil(cliente):
    acc = lambda quien: cliente.get("/api/me", headers=cliente.como(quien)).json()["access"]  # noqa: E731
    assert acc("nexpos")["domains"] == {} and set(acc("nexpos")["sections"]) == {*acceso.SECCIONES_DE_EQUIPO, "plataforma/accesos"}
    assert acc("cumplimiento")["sections"] == {"riesgo/cumplimiento": "operador", "plataforma/auditoria": "administrador",
                                              "plataforma/reportes": "lector", "plataforma/accesos": "lector"}
    assert acc("seguridad")["domains"]["riesgo"] == "operador" and acc("seguridad")["sections"]["riesgo/cumplimiento"] == "lector"
    assert "riesgo/hallazgos" in acc("finops+nexpos")["sections"] and "activos/recursos" not in acc("finops+nexpos")["sections"]


def test_area_y_equipo_se_suman(cliente):
    h = cliente.como("finops+nexpos")
    assert cliente.get("/api/costos/alertas", headers=h).status_code == 200
    assert len(cliente.get("/api/activos/recursos", headers=h).json()["items"]) == 5  # finops ve activos completo
    assert [x["id"] for x in cliente.get("/api/findings", headers=h).json()["items"]] == [1]  # riesgo, solo lo del equipo


def test_la_ia_solo_tiene_las_herramientas_y_los_datos_del_perfil(cliente):
    cliente.get("/api/me", headers=cliente.como("admin"))
    nexpos = {h.nombre: h for h in herramientas.para_asistente(None, acceso.de_perfil("equipo:nexpos"))}
    assert set(nexpos) == herramientas.CON_ALCANCE | {"buscar_conocimiento"}
    llamadas = {"buscar_recursos": {}, "recursos_nuevos": {}, "servicios": {}, "hallazgos": {"estado": "todos"}, "incidentes": {},
                "incidente": {"id": 1}}
    for nombre, args in llamadas.items():
        r = json.dumps(nexpos[nombre].funcion(**args), default=str)
        assert AJENO not in r and '"error"' not in r and ("nexpos" in r.lower() or "poscaido" in r.lower()), nombre
    assert "error" in nexpos["incidente"].funcion(id=3)
    assert "error" in nexpos["buscar_conocimiento"].funcion(consulta="redis", tipo="incidente")
    # El modelo no puede quitarse el alcance: no está en el esquema y la guarda rechaza argumentos desconocidos.
    from app.ai import agente
    assert "Argumento desconocido" in agente.ejecutar(nexpos["hallazgos"], {"alcance": None})["error"]
    finops = {h.nombre for h in herramientas.para_asistente(None, acceso.de_perfil("area:finops"))}
    assert "costos" in finops and not finops & {"hallazgos", "cumplimiento", "incidentes", "incidente"}
    assert set(herramientas.DOMINIO) == {h.nombre for h in herramientas.para_asistente(None)}  # toda herramienta tiene dominio


def test_el_chat_de_un_perfil_no_cae_al_agente_que_ve_todo(cliente):
    r = cliente.post("/api/chat", headers=cliente.como("nexpos"), json={"message": "¿qué hay?"})
    assert r.status_code == 503 and "perfil" in r.json()["detail"]


def test_un_token_mcp_ve_lo_de_su_perfil(cliente):
    def rpc(token, metodo, **params):
        return cliente.post("/mcp", headers={"Authorization": f"Bearer {token}"},
                            json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}).json()["result"]
    emitir = lambda perfil: cliente.post("/api/ia/mcp/tokens", headers=cliente.como("admin"), json={"nombre": "t", "perfil": perfil})  # noqa: E731
    token = emitir("equipo:nexpos").json()["token"]
    assert {h["name"] for h in rpc(token, "tools/list")["tools"]} == herramientas.CON_ALCANCE | {"buscar_conocimiento"}
    assert AJENO not in rpc(token, "tools/call", name="hallazgos", arguments={"estado": "todos"})["content"][0]["text"]
    assert rpc(token, "tools/call", name="costos", arguments={})["isError"] is True  # no existe para su perfil
    assert AJENO in rpc(emitir(None).json()["token"], "tools/call", name="hallazgos", arguments={})["content"][0]["text"]
    assert emitir("equipo:otro").status_code == 400
    huerfano = mcp.emitir("viejo", 1, "admin", perfil="equipo:borrado")["token"]
    assert [h["name"] for h in rpc(huerfano, "tools/list")["tools"]] == ["buscar_conocimiento"]


def test_ver_como_muestra_lo_mismo_que_el_perfil_y_solo_lee(cliente, monkeypatch):
    como = lambda quien, perfil: {**cliente.como(quien), "X-Ver-Como": perfil}  # noqa: E731
    sin_cache = lambda d: {k: v for k, v in d.items() if k != "source"} if isinstance(d, dict) else d  # noqa: E731
    h = como("admin", "equipo:nexpos")
    for m, r in rutas():
        if m == "GET" and r not in ("/api/me", "/api/inicio/pendientes", "/api/accesos", "/api/accesos/revision"):  # pendientes y solicitudes son del actor
            p = {"params": {"uid": "azure:n"}} if r.endswith("ficha") else {}
            real, visto = cliente.get(r, headers=cliente.como("nexpos"), **p), cliente.get(r, headers=h, **p)
            assert (visto.status_code, AJENO in visto.text) == (real.status_code, False), r
            if visto.status_code == 200 and "json" in visto.headers.get("content-type", ""):
                assert sin_cache(visto.json()) == sin_cache(real.json()), r
    assert AJENO not in cliente.get("/api/inicio/pendientes", headers=h).text
    me = cliente.get("/api/me", headers=h).json()
    assert (me["viewing_as"], me["access"]["teams"], me["view_as_options"]) == ("equipo:nexpos", ["nexpos"], [])
    assert me["upn"] == "admin@x"  # sigue siendo quien es: la auditoría lo nombra
    assert "equipo:nexpos" in cliente.get("/api/me", headers=cliente.como("admin")).json()["view_as_options"]
    # Ni siquiera un perfil que puede escribir deja escribir; el chat sí, para comprobar su aislamiento.
    for m, r in rutas():
        if not acceso.es_lectura(m, r):
            assert cliente.request(m, r, headers=como("admin", "area:plataforma"), json={}).status_code == 403, (m, r)
    assert cliente.post("/api/chat", headers=h, json={"message": "¿qué hay?"}).status_code == 503  # llega al chat limitado
    assert cliente.post("/api/incidents/2/status", headers=como("admin", "area:soporte"), json={"status": "reconocido"}).status_code == 403
    assert "solo lectura" in cliente.post("/api/sync", headers=como("admin", "area:plataforma"), json={}).json()["detail"]
    with db.session_scope() as s:
        from app.db.models import AuditLog
        vistas = [(a.actor, a.target) for a in s.query(AuditLog).filter(AuditLog.action == "acceso.ver_como")]
    assert vistas == [("admin@x", "equipo:nexpos")]


def test_solo_un_administrador_puede_ver_como_otro(cliente, monkeypatch):
    for quien in ("plataforma", "nexpos", "nadie"):
        for ruta in ("/api/me", "/api/findings", "/api/costos/alertas"):
            r = cliente.get(ruta, headers={**cliente.como(quien), "X-Ver-Como": "area:direccion"})
            assert r.status_code == 403, (quien, ruta)
        assert cliente.get("/api/me", headers=cliente.como(quien)).json()["view_as_options"] == []
    monkeypatch.setenv("AUTHZ_GROUP_OPERATOR", "g-sspm")
    assert cliente.get("/api/me", headers={**cliente.como("sspm"), "X-Ver-Como": "area:finops"}).status_code == 403  # operador no basta
    assert cliente.get("/api/me", headers={**cliente.como("admin"), "X-Ver-Como": "equipo:otro"}).status_code == 403
    monkeypatch.delenv("AUTHZ_AREAS")
    monkeypatch.delenv("AUTHZ_TEAMS")
    assert cliente.get("/api/me", headers=cliente.como("admin")).json()["view_as_options"] == []
    assert cliente.get("/api/me", headers={**cliente.como("admin"), "X-Ver-Como": "area:finops"}).status_code == 403


def test_apagado_rige_el_rol_de_siempre_y_mal_escrito_no_abre_nada(cliente, monkeypatch):
    monkeypatch.delenv("AUTHZ_AREAS")
    monkeypatch.delenv("AUTHZ_TEAMS")
    assert len(cliente.get("/api/findings", headers=cliente.como("nadie")).json()["items"]) == 3
    monkeypatch.setenv("AUTHZ_TEAMS", "{esto no es json")
    assert cliente.get("/api/findings", headers=cliente.como("nexpos")).status_code == 403
    assert cliente.get("/api/findings", headers=cliente.como("admin")).status_code == 200


def test_un_acceso_temporal_suma_el_perfil_aprobado_por_otro_y_vence_solo(cliente):
    h, admin = cliente.como("nexpos"), cliente.como("admin")
    pedir = lambda quien, perfil, horas=4: cliente.post("/api/accesos", headers=cliente.como(quien),  # noqa: E731
                                                       json={"profile": perfil, "hours": horas, "reason": "revisar el gasto del mes"})
    assert cliente.get("/api/costos/alertas", headers=h).status_code == 403
    r = pedir("nexpos", "area:finops")
    assert r.status_code == 201 and r.json()["status"] == "pendiente"
    id_ = r.json()["id"]
    assert pedir("nexpos", "area:finops").status_code == 409 and pedir("nexpos", "equipo:nexpos").status_code == 400  # repetido o ya suyo
    assert pedir("nexpos", "area:inventada").status_code == 400 and pedir("nexpos", "area:soporte", 5).status_code == 400
    assert pedir("admin", "area:finops").status_code == 400  # ya ve todo
    assert pedir("nadie", "equipo:sspm").status_code == 201  # sin perfil también se pide
    # Lo propio no se ve como de otro: nexpos solo ve sus solicitudes; el administrador, todas.
    assert [x["id"] for x in cliente.get("/api/accesos", headers=h).json()["items"]] == [id_]
    assert len(cliente.get("/api/accesos", headers=admin).json()["items"]) == 2

    # Aprueba un administrador, y nadie lo suyo ni con "Ver como".
    for quien in ("nexpos", "plataforma"):
        assert cliente.post(f"/api/accesos/{id_}/aprobar", headers=cliente.como(quien)).status_code == 403
    assert cliente.post(f"/api/accesos/{id_}/aprobar", headers={**admin, "X-Ver-Como": "area:plataforma"}).status_code == 403
    assert any(p["type"] == "acceso" for p in cliente.get("/api/inicio/pendientes", headers=admin).json()["items"])
    r = cliente.post(f"/api/accesos/{id_}/aprobar", headers=admin).json()
    assert r["status"] == "aprobado" and r["decided_by"] == "admin@x"
    assert cliente.post(f"/api/accesos/{id_}/aprobar", headers=admin).status_code == 409

    assert cliente.get("/api/costos/alertas", headers=h).status_code == 200
    me = cliente.get("/api/me", headers=h).json()["access"]
    assert me["profiles"] == ["finops"] and me["teams"] == ["nexpos"]
    assert [x["id"] for x in cliente.get("/api/findings", headers=h).json()["items"]] == [1]  # sigue sin ver lo de otro equipo
    vence = datetime.fromisoformat(r["expires_at"])
    assert accesos.vigentes("nexpos", vence - timedelta(minutes=1)) == ["area:finops"] and accesos.vigentes("nexpos", vence) == []

    assert cliente.post(f"/api/accesos/{id_}/revocar", headers=admin).json()["status"] == "revocado"
    assert cliente.get("/api/costos/alertas", headers=h).status_code == 403
    with db.session_scope() as s:
        a = s.query(AuditLog).filter(AuditLog.action == "acceso.aprobar").one()
        assert (a.actor, a.detail["solicitante"], a.detail["perfil"]) == ("admin@x", "nexpos@x", "area:finops")
        assert [x.action for x in s.query(AuditLog).order_by(AuditLog.id)].count("acceso.pedir") == 2


def test_una_cuota_mayor_de_ia_multiplica_el_cupo_mientras_dura(cliente, monkeypatch):
    from app.llm import limits

    monkeypatch.setattr(config, "LLM_MAX_REQUESTS_PER_HOUR", 2)
    limits.reiniciar()
    gastar = lambda: [limits.consumir("finops@x", factor=accesos.factor_de_cuota("finops@x")) for _ in range(3)]  # noqa: E731
    with pytest.raises(limits.LimiteExcedido):
        gastar()
    # La pide incluso quien ve todo; la aprueba otro administrador.
    r = cliente.post("/api/accesos", headers=cliente.como("finops"), json={"profile": "cuota:5", "hours": 1, "reason": "cierre de mes con el chat"})
    assert r.status_code == 201
    assert cliente.post("/api/accesos", headers=cliente.como("admin"), json={"profile": "cuota:9", "hours": 1, "reason": "no existe esa"}).status_code == 400
    assert "cuota de IA ×5" in str(cliente.get("/api/inicio/pendientes", headers=cliente.como("admin")).json())
    cliente.post(f"/api/accesos/{r.json()['id']}/aprobar", headers=cliente.como("admin"))
    assert accesos.factor_de_cuota("FINOPS@x") == 5 and accesos.vigentes("finops") == []  # no es un perfil
    limits.reiniciar()
    gastar()  # 3 de 10
    vence = datetime.fromisoformat(cliente.get("/api/accesos", headers=cliente.como("admin")).json()["items"][0]["expires_at"])
    assert accesos.factor_de_cuota("finops@x", vence) == 1


def test_la_revision_trimestral_confirma_quien_tiene_que_y_nadie_lo_suyo(cliente, monkeypatch):
    from app.dominios.plataforma import revision

    personas = ["admin", "nexpos", "sspm", "finops", "ana+finops"]
    grupos_de = lambda quien: [ADMIN] if quien == "admin" else [GRUPOS[g] for g in quien.split("+") if g in GRUPOS]  # noqa: E731
    monkeypatch.setattr(revision, "_miembros", lambda gid: [{"oid": p, "name": p, "upn": f"{p}@x"} for p in personas
                                                            if gid.lower() in [g.lower() for g in grupos_de(p)]])
    revision._olvidar()
    ver = lambda quien: {p["profile"]: p for p in cliente.get("/api/accesos/revision", headers=cliente.como(quien)).json()["profiles"]}  # noqa: E731
    todo = ver("admin")
    assert [m["oid"] for m in todo["area:finops"]["members"]] == ["finops", "ana+finops"] and "rol:administrador" in todo
    # Un miembro revisa su grupo y nada más; un equipo, su equipo; un acceso temporal no cuenta como miembro.
    assert set(ver("finops")) == {"area:finops"} and set(ver("nexpos")) == {"equipo:nexpos"} and ver("soporte") == {}
    decidir = lambda quien, perfil, oid, d="confirmado": cliente.post("/api/accesos/revision", headers=cliente.como(quien),  # noqa: E731
                                                                     json={"profile": perfil, "member_oid": oid, "decision": d})
    assert decidir("finops", "area:finops", "finops").status_code == 403  # lo suyo, no
    assert decidir("nexpos", "area:finops", "finops").status_code == 403  # otro grupo, no
    assert decidir("finops", "area:finops", "nexpos").status_code == 404  # no está en el grupo
    pendientes_de = lambda quien: str(cliente.get("/api/inicio/pendientes", headers=cliente.como(quien)).json())  # noqa: E731
    assert "1 sin confirmar" in pendientes_de("finops")  # ana; lo suyo no cuenta
    assert decidir("finops", "area:finops", "ana+finops").status_code == 200
    assert "sin confirmar" not in pendientes_de("finops")
    assert decidir("admin", "area:finops", "finops", "quitar").status_code == 200
    assert decidir("admin", "area:finops", "finops").status_code == 200 and decidir("admin", "area:finops", "finops", "quitar").status_code == 200
    filas = {m["oid"]: m["decision"] for m in ver("admin")["area:finops"]["members"]}
    assert filas == {"finops": "quitar", "ana+finops": "confirmado"}
    pendientes = [p["title"] for p in cliente.get("/api/inicio/pendientes", headers=cliente.como("admin")).json()["items"] if p["type"] == "revision"]
    assert "Quitar a finops@x de area finops" in pendientes
    with db.session_scope() as s:
        assert [a.action for a in s.query(AuditLog).filter(AuditLog.action.like("acceso.revision.%"))].count("acceso.revision.quitar") == 2
    # Sin Graph, la página lo dice y no deja decidir.
    monkeypatch.setattr(revision, "_miembros", lambda gid: (_ for _ in ()).throw(RuntimeError("Graph respondió 403")))
    revision._olvidar()
    assert "Graph respondió 403" in cliente.get("/api/accesos/revision", headers=cliente.como("admin")).json()["graph_error"]
    assert decidir("admin", "area:finops", "finops").status_code == 503


def test_los_hallazgos_se_filtran_y_paginan_en_el_servidor(cliente):
    """Plan 15, A2: conteos del alcance y del filtro de cuentas, items de la página."""
    h = cliente.como("admin")
    r = cliente.get("/api/findings", headers=h, params={"estado": "activos", "por_pagina": 2}).json()
    assert (len(r["items"]), r["total"], r["by_status"], r["page"]) == (2, 3, {"abierto": 3}, 1)
    assert len(cliente.get("/api/findings", headers=h, params={"estado": "activos", "por_pagina": 2, "pagina": 2}).json()["items"]) == 1
    assert cliente.get("/api/findings", headers=h, params={"estado": "resuelto"}).json()["total"] == 0
    solo = cliente.get("/api/findings", headers=h, params={"accounts": "azure:sub/2"}).json()
    assert solo["total"] == 0 and solo["by_status"] == {}  # los tres hallazgos son de azure:sub/1
    assert cliente.get("/api/findings", headers=h, params={"estado": "inventado"}).status_code == 422
