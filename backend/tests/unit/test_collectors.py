"""
Recolectores contra SQLite con dobles de los servicios: sin Azure.

Lo central es el ciclo de vida de los hallazgos (criterio de salida de la
fase 1: "un hallazgo corregido se marca resuelto solo") y que una consulta
fallida nunca se lea como "ya no hay problema".
"""

import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401  (aisla las pruebas del .env local)

import pytest  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from app.collectors import costs, findings, inventory, kpis, run  # noqa: E402
from app.collectors.common import Contexto  # noqa: E402
from app.providers.azure.provider import AzureProvider  # noqa: E402
from app.core import config  # noqa: E402
from app.db import engine as db  # noqa: E402
from app.db.models import Account, Base, CollectorRun, CostDaily, Finding, FindingEvent, KpiDaily, Resource  # noqa: E402

SUB = "11111111-1111-1111-1111-111111111111"
RG = f"/subscriptions/{SUB}/resourceGroups/rg"
KV = f"{RG}/providers/Microsoft.KeyVault/vaults/kv1"
NSG = f"{RG}/providers/Microsoft.Network/networkSecurityGroups/nsg1"
DIA = datetime(2026, 10, 8, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    db.reset_engine()
    Base.metadata.create_all(db.get_engine())
    yield
    db.reset_engine()


class SecOps:
    def __init__(self):
        self.findings = []
        self.failed = []

    def build_report(self, subs, strict=False):
        assert strict, "el recolector debe pedir el modo estricto"
        return {"findings": list(self.findings), "failed_queries": list(self.failed)}


class Inventario:
    def __init__(self):
        self.recursos = []
        self.avisos = []

    def _fetch_all_resources(self, subs, force_refresh=False, strict=False):
        assert strict
        return list(self.recursos), list(self.avisos)

    def get_manual_creations(self, subs, limit=100):
        return {"manualCreations": [{"id": KV, "createdBy": "ana@contoso.com"}], "available": True}

    def get_summary(self, subs, force_refresh=False):
        return {"tagCompliancePercentage": 87.5, "nonCompliantResources": 4,
                "shadowItCandidates": 2, "resourcesWithoutOwnerCandidate": 1}


class Costos:
    def __init__(self):
        self.filas = []
        self.dias_pedidos = []

    def get_daily_cost_by_resource(self, subs, days=30, pace_seconds=0.0):
        self.dias_pedidos.append(days)
        return {"status": "success", "rows": list(self.filas),
                "coverage": {"covered": [SUB], "denied": [], "failed": []}}


def contexto(momento=DIA, **kw):
    """Dobles de los servicios de Azure envueltos en un AzureProvider real: prueban el mapeo y el recolector juntos."""
    inv, cost, sec = kw.get("inv", Inventario()), kw.get("cost", Costos()), kw.get("sec", SecOps())
    proveedor = AzureProvider(inv, cost, sec, getattr(inv, "_tfstate", None), espera_reintento=0)
    return Contexto(azure=None, inventory=inv, cost=cost, secops=sec, subscription_ids=[SUB],
                    subscription_names={SUB: "lab"}, momento=momento, proveedor=proveedor)


def correr(modulo, ctx):
    with db.session_scope() as s:
        return modulo.recolectar(ctx, s)


def hallazgo_kv(**extra):
    return {"id": KV, "name": "kv1", "subscriptionId": SUB, "tipo": "keyvault", "severidad": "critica", **extra}


def estados():
    with db.session_scope() as s:
        return {f.resource_uid.rsplit("/", 1)[-1]: f.status for f in s.scalars(select(Finding))}


def eventos():
    with db.session_scope() as s:
        return [e.kind for e in s.scalars(select(FindingEvent).order_by(FindingEvent.id))]


# ---------------------------------------------------------------- hallazgos

def test_ciclo_de_vida_detectado_resuelto_reabierto():
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    r = correr(findings, contexto(sec=sec))
    assert r.detail["nuevos"] == 1 and estados() == {"kv1": "abierto"}

    # Mismo hallazgo al dia siguiente: no se duplica ni genera eventos.
    correr(findings, contexto(DIA + timedelta(days=1), sec=sec))
    assert eventos() == ["detectado"]

    # Corregido en Azure: deja de aparecer y se resuelve solo.
    sec.findings = []
    r = correr(findings, contexto(DIA + timedelta(days=2), sec=sec))
    assert r.detail["resueltos"] == 1 and estados() == {"kv1": "resuelto"}

    # Vuelve a aparecer: se reabre, no se crea otro.
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(DIA + timedelta(days=3), sec=sec))
    assert estados() == {"kv1": "abierto"}
    assert eventos() == ["detectado", "resuelto", "reabierto"]
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Finding)) == 1


def test_una_consulta_fallida_no_resuelve_nada():
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))

    sec.findings, sec.failed = [], ["keyvaults"]
    r = correr(findings, contexto(DIA + timedelta(days=1), sec=sec))
    assert r.status == "parcial"
    assert estados() == {"kv1": "abierto"}


def test_la_aceptacion_vencida_reabre_el_hallazgo():
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))
    with db.session_scope() as s:
        f = s.scalars(select(Finding)).one()
        f.status, f.accepted_until = "aceptado", date(2026, 10, 10)

    correr(findings, contexto(datetime(2026, 10, 10, 6, tzinfo=timezone.utc), sec=sec))
    assert estados() == {"kv1": "aceptado"}  # vence al terminar ese dia
    correr(findings, contexto(datetime(2026, 10, 11, 6, tzinfo=timezone.utc), sec=sec))
    assert estados() == {"kv1": "abierto"}
    assert eventos()[-1] == "vencido"


def test_cada_regla_de_un_nsg_es_un_hallazgo():
    sec = SecOps()
    sec.findings = [
        {"id": NSG, "subscriptionId": SUB, "tipo": "nsg", "severidad": "alta", "ruleName": "ssh", "port": "22"},
        {"id": NSG, "subscriptionId": SUB, "tipo": "nsg", "severidad": "alta", "ruleName": "rdp", "port": "3389"},
    ]
    correr(findings, contexto(sec=sec))
    assert estados() == {"ssh": "abierto", "rdp": "abierto"}


# ---------------------------------------------------------------- inventario

def recurso(rid, nombre, tipo="Microsoft.KeyVault/vaults"):
    return {"id": rid, "name": nombre, "type": tipo, "subscriptionId": SUB, "resourceGroup": "rg",
            "location": "eastus2", "tags": {"Environment": "dev"}}


def test_inventario_altas_bajas_y_regreso():
    inv = Inventario()
    otro = f"{RG}/providers/Microsoft.Storage/storageAccounts/st1"
    inv.recursos = [recurso(KV, "kv1"), recurso(otro, "st1", "Microsoft.Storage/storageAccounts")]
    r = correr(inventory, contexto(inv=inv))
    assert r.detail["new"] == 2

    with db.session_scope() as s:
        kv = s.get(Resource, "azure:" + KV.lower())
        assert kv.canonical_type == "secrets.vault"
        assert kv.created_by == "ana@contoso.com"
        assert kv.account_uid == f"azure:sub/{SUB}"

    inv.recursos = [recurso(KV, "kv1")]
    r = correr(inventory, contexto(DIA + timedelta(days=1), inv=inv))
    assert r.detail["deleted"] == 1
    with db.session_scope() as s:
        assert s.get(Resource, "azure:" + otro.lower()).deleted_at is not None

    inv.recursos.append(recurso(otro, "st1", "Microsoft.Storage/storageAccounts"))
    correr(inventory, contexto(DIA + timedelta(days=2), inv=inv))
    with db.session_scope() as s:
        assert s.get(Resource, "azure:" + otro.lower()).deleted_at is None


def test_inventario_incompleto_no_marca_bajas():
    inv = Inventario()
    inv.recursos = [recurso(KV, "kv1")]
    correr(inventory, contexto(inv=inv))

    inv.recursos, inv.avisos = [], ["Throttling detectado en Azure Resource Graph."]
    with pytest.raises(RuntimeError, match="incompleto"):
        correr(inventory, contexto(DIA + timedelta(days=1), inv=inv))
    with db.session_scope() as s:
        assert s.get(Resource, "azure:" + KV.lower()).deleted_at is None


# ---------------------------------------------------------------- costos

def fila_costo(dia, monto, servicio="Key Vault", rid=KV):
    return {"subscription_id": SUB, "date": dia, "resource_id": rid.lower(), "service_name": servicio,
            "cost": monto, "currency": "USD"}


def test_costos_reemplazan_la_ventana_y_luego_usan_siete_dias():
    cost = Costos()
    cost.filas = [fila_costo("2026-10-06", 1.0), fila_costo("2026-10-07", 2.0), fila_costo("2026-10-07", 0.5, "", "")]
    run.ejecutar("costs", costs.recolectar, contexto(cost=cost))

    # Cost Management corrige el dia 7 al dia siguiente: se reemplaza, no se suma.
    cost.filas = [fila_costo("2026-10-06", 1.0), fila_costo("2026-10-07", 3.0), fila_costo("2026-10-07", 0.5, "", "")]
    run.ejecutar("costs", costs.recolectar, contexto(DIA + timedelta(days=1), cost=cost))

    assert cost.dias_pedidos == [costs.DIAS_INICIALES, costs.DIAS_MOVILES]
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(CostDaily)) == 3
        assert float(s.scalar(select(func.sum(CostDaily.billed_cost)))) == pytest.approx(4.5)
        sin_recurso = s.scalars(select(CostDaily).where(CostDaily.resource_uid == "")).one()
        assert float(sin_recurso.billed_cost) == pytest.approx(0.5)


def test_costos_reintentan_las_suscripciones_que_fallan():
    """Un 429 de Cost Management no deja la suscripcion sin dato hasta el dia siguiente."""
    otra, rota = "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"

    class Limitado:
        def __init__(self):
            self.pedidos = []

        def get_daily_cost_by_resource(self, subs, days=30, pace_seconds=0.0):
            self.pedidos.append(list(subs))
            primera = len(self.pedidos) == 1
            cubiertas = [s for s in subs if s == SUB or (s == otra and not primera)]
            filas = [{**fila_costo("2026-10-07", 1.0), "subscription_id": s} for s in subs]
            return {"status": "success", "rows": filas,
                    "coverage": {"covered": cubiertas, "denied": [], "failed": [s for s in subs if s not in cubiertas]}}

    # La suscripcion que falla dos veces conserva lo que ya tenia.
    with db.session_scope() as s:
        s.add(CollectorRun(collector="costs", started_at=DIA, finished_at=DIA, status="ok", items=1,
                           detail={"window_days": costs.DIAS_INICIALES}))
        s.add(CostDaily(charge_date=date(2026, 10, 6), account_uid=f"azure:sub/{rota}", resource_uid="",
                        service_name="Previo", billed_cost=7, effective_cost=7, currency="USD", source="query"))
    cost = Limitado()
    ctx = Contexto(azure=None, inventory=None, cost=cost, secops=None, subscription_ids=[SUB, otra, rota],
                   momento=DIA, proveedor=AzureProvider(None, cost, None, espera_reintento=0))
    r = correr(costs, ctx)

    assert cost.pedidos == [[SUB, otra, rota], [otra, rota]]
    assert r.status == "parcial" and r.detail["recovered_on_retry"] == 1
    # El detalle usa cuentas canónicas, no ids de suscripción.
    assert r.detail["covered"] == 2 and r.detail["failed"] == [f"azure:sub/{rota}"]
    with db.session_scope() as s:
        cuentas = sorted(c for (c,) in s.execute(select(CostDaily.account_uid)).all())
    assert cuentas == [f"azure:sub/{SUB}", f"azure:sub/{otra}", f"azure:sub/{rota}"]


# ---------------------------------------------------------------- KPIs y ejecucion

def test_kpis_del_dia_son_idempotentes():
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    inv = Inventario()
    inv.recursos = [recurso(KV, "kv1")]
    correr(inventory, contexto(inv=inv))
    correr(findings, contexto(sec=sec))
    correr(kpis, contexto(inv=inv))
    correr(kpis, contexto(inv=inv))
    with db.session_scope() as s:
        valores = {(k.scope, k.metric): float(k.value) for k in s.scalars(select(KpiDaily))}
    assert valores[("all", "resources_total")] == 1
    assert valores[("all", "findings_open_critica")] == 1
    assert valores[("all", "tag_compliance_pct")] == 87.5
    assert len(valores) == len(set(valores))


def test_un_recolector_que_falla_queda_registrado():
    def roto(ctx, session):
        raise ValueError("Resource Graph devolvio 503")

    assert run.ejecutar("inventory", roto, contexto()) == "error"
    with db.session_scope() as s:
        corrida = s.scalars(select(CollectorRun)).one()
    assert corrida.status == "error" and "503" in corrida.error and corrida.finished_at is not None


def test_el_cliente_estricto_no_confunde_error_con_vacio():
    from app.providers.azure import AzureClient

    cliente = AzureClient(connect=False)
    assert cliente.query_azure_resource_graph("resources") == []
    with pytest.raises(RuntimeError):
        cliente.query_azure_resource_graph("resources", raise_errors=True)


# ---------------------------------------------------------------- independencia de la nube

def test_los_recolectores_no_dependen_de_azure():
    """El mismo camino con otra nube: el proveedor en memoria cumple el contrato (tests/contract)."""
    from tests.contract.proveedores import FabricaMemoria

    proveedor = FabricaMemoria().normal()
    ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, momento=DIA,
                   proveedor=proveedor, cuentas=proveedor.cuentas())
    assert run.ejecutar("inventory", inventory.recolectar, ctx) == "ok"
    assert run.ejecutar("costs", costs.recolectar, ctx) == "parcial"  # la cuenta b no tiene permiso de costos
    assert run.ejecutar("findings", findings.recolectar, ctx) == "ok"

    with db.session_scope() as s:
        assert {(a.uid, a.provider, a.parent) for a in s.scalars(select(Account))} == {
            ("memoria:acct/a", "memoria", None), ("memoria:acct/b", "memoria", "memoria:org/1")}
        recursos = {r.uid: r for r in s.scalars(select(Resource))}
        assert recursos["memoria:res/a/vault-1"].in_iac_state is True
        assert recursos["memoria:res/a/thing"].in_iac_state is False
        assert recursos["memoria:res/b/app"].created_by == "ana@contoso.example"
        assert {c.account_uid for c in s.scalars(select(CostDaily))} == {"memoria:acct/a"}
        assert sorted(f.rule_id for f in s.scalars(select(Finding))) == [
            "secrets.vault-public-network", "web.https-not-enforced"]


def test_sin_iac_ni_actividad_el_inventario_sigue_y_no_inventa():
    from app.providers.base import Capacidad
    from tests.contract.proveedores import FabricaMemoria

    proveedor = FabricaMemoria().normal()
    proveedor.soporta = frozenset({Capacidad.INVENTARIO})
    ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, momento=DIA,
                   proveedor=proveedor, cuentas=proveedor.cuentas())
    r = correr(inventory, ctx)
    assert r.detail["iac_index"] is False and r.detail["known_creators"] == 0
    with db.session_scope() as s:
        # "No se sabe" (None), no "no gestionado" (False).
        assert {r.in_iac_state for r in s.scalars(select(Resource))} == {None}


def test_una_regla_sin_evidencia_no_resuelve_sus_hallazgos_en_ninguna_nube():
    from tests.contract.proveedores import FabricaMemoria

    fabrica = FabricaMemoria()
    proveedor = fabrica.normal()
    ctx = Contexto(azure=None, inventory=None, cost=None, secops=None, momento=DIA,
                   proveedor=proveedor, cuentas=proveedor.cuentas())
    correr(findings, ctx)
    proveedor.reglas_sin_evidencia = {fabrica.regla_que_puede_fallar}
    r = correr(findings, Contexto(azure=None, inventory=None, cost=None, secops=None, momento=DIA + timedelta(days=1),
                                  proveedor=proveedor, cuentas=proveedor.cuentas()))
    assert r.status == "parcial" and r.detail["rules_without_evidence"] == [fabrica.regla_que_puede_fallar]
    assert r.detail["resueltos"] == 0


# ---------------------------------------------------------------- avisos

class Webhook:
    def __init__(self, codigo=200):
        self.enviados, self.codigo = [], codigo

    def __call__(self, url, json=None, timeout=None, data=None, files=None):
        # Discord con adjunto: el mensaje va en payload_json y el archivo en files.
        self.enviados.append((url, json if data is None else __import__("json").loads(data["payload_json"]), files))
        return type("R", (), {"status_code": self.codigo})()


def avisar(monkeypatch, momento, webhook, url="https://prod.westus.logic.azure.com/workflows/x?sig=SECRETO"):
    from app.collectors import notify
    monkeypatch.setenv("NOTIFY_WEBHOOK_URL", url)
    monkeypatch.setattr(notify.requests, "post", webhook)
    return run.ejecutar("notify", notify.recolectar, contexto(momento))


def test_un_hallazgo_critico_se_avisa_una_sola_vez(monkeypatch):
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))
    webhook = Webhook()

    assert avisar(monkeypatch, DIA, webhook) == "ok"
    assert len(webhook.enviados) == 1
    tarjeta = webhook.enviados[0][1]["attachments"][0]["content"]
    assert "kv1" in tarjeta["body"][1]["text"] and tarjeta["actions"][0]["url"].endswith("/#/riesgo/hallazgos")

    # Sigue abierto al dia siguiente: no hay evento nuevo, no se repite.
    correr(findings, contexto(DIA + timedelta(days=1), sec=sec))
    assert avisar(monkeypatch, DIA + timedelta(days=1), webhook) == "ok"
    assert len(webhook.enviados) == 1


def test_cada_area_recibe_solo_la_parte_del_aviso_diario_de_sus_dominios(monkeypatch):
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))
    monkeypatch.setenv("NOTIFY_AREA_WEBHOOKS", '{"seguridad": "https://hooks.slack.com/seg", "finops": "https://hooks.slack.com/fin"}')
    webhook = Webhook()

    assert avisar(monkeypatch, DIA, webhook) == "ok"
    assert [u for u, *_ in webhook.enviados][1:] == ["https://hooks.slack.com/seg"]  # el general y seguridad; FinOps no
    assert "kv1" in webhook.enviados[1][1]["text"]


def test_si_el_webhook_falla_se_reintenta_sin_exponer_la_url(monkeypatch):
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))

    assert avisar(monkeypatch, DIA, Webhook(500)) == "error"
    with db.session_scope() as s:
        error = s.scalars(select(CollectorRun).where(CollectorRun.collector == "notify")).one().error
    assert "SECRETO" not in error and "500" in error

    webhook = Webhook()
    assert avisar(monkeypatch, DIA + timedelta(days=1), webhook) == "ok"
    assert len(webhook.enviados) == 1


def test_dos_fallas_seguidas_de_un_recolector_se_avisan_por_slack(monkeypatch):
    with db.session_scope() as s:
        for dias in (2, 1):
            momento = DIA - timedelta(days=dias) + timedelta(hours=1)
            s.add(CollectorRun(collector="costs", started_at=momento, finished_at=momento, status="error", items=0, detail={}))
    webhook = Webhook()
    assert avisar(monkeypatch, DIA, webhook, url="https://hooks.slack.com/services/T/B/x") == "ok"
    assert "costs" in webhook.enviados[0][1]["text"]


def test_discord_recibe_un_embed_con_enlace(monkeypatch):
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))
    webhook = Webhook(204)
    assert avisar(monkeypatch, DIA, webhook, url="https://discord.com/api/webhooks/1/x") == "ok"
    embed = webhook.enviados[0][1]["embeds"][0]
    assert "kv1" in embed["description"] and embed["url"].endswith("/#/riesgo/hallazgos")


def gasto(dia, monto, cuenta=f"azure:sub/{SUB}"):
    with db.session_scope() as s:
        s.add(CostDaily(charge_date=dia, account_uid=cuenta, resource_uid="", service_name="x",
                        billed_cost=monto, effective_cost=monto, currency="USD", source="query"))


def test_una_anomalia_sembrada_se_avisa_una_vez(monkeypatch):
    monkeypatch.delenv("MONTHLY_BUDGETS_USD", raising=False)
    for i in range(2, 17):
        gasto(DIA.date() - timedelta(days=i), 0.20)
    gasto(DIA.date() - timedelta(days=1), 3.00)  # 15 veces la media
    webhook = Webhook()

    assert avisar(monkeypatch, DIA, webhook) == "ok"
    embed = webhook.enviados[0][1]["attachments"][0]["content"]["body"][1]["text"]
    assert "Gasto diario anómalo" in embed and "3.00 USD" in embed

    # El dia sigue en la ventana de revision al dia siguiente: no se repite.
    assert avisar(monkeypatch, DIA + timedelta(days=1), webhook) == "ok"
    assert len(webhook.enviados) == 1

    # Y queda como alerta de costo gestionable, una sola vez, con su explicación de la IA.
    from fastapi.testclient import TestClient

    from app import llm
    from app.db.models import CostEvent
    from app.llm.base import Respuesta
    from app.main import app
    with db.session_scope() as s:
        e = s.scalars(select(CostEvent)).one()
        assert (e.kind, e.status, round(e.amount, 2), e.day) == ("anomalia", "abierto", 3.0, DIA.date() - timedelta(days=1))
        evento_id = e.id
    c = TestClient(app)
    assert c.get("/api/costos/alertas?estado=vivos").json()["open"] == 1
    r = c.post(f"/api/costos/alertas/{evento_id}", json={"status": "resuelto", "note": "Prueba de carga del equipo de datos"}).json()
    assert (r["status"], r["note"]) == ("resuelto", "Prueba de carga del equipo de datos") and r["assignee"]
    assert c.get("/api/costos/alertas?estado=vivos").json()["open"] == 0

    class Modelo:
        nombre, modelo = "f", "f"

        def generar(self, sistema, mensaje, **k):
            self.mensaje = mensaje
            return Respuesta(texto="**Qué pasó** el gasto subió a 3 USD", modelo="f")

    modelo = Modelo()
    llm.reiniciar(modelo)
    try:
        assert c.post(f"/api/costos/alertas/{evento_id}/explicacion").json()["explanation"].startswith("**Qué pasó**")
    finally:
        llm.reiniciar(None)
    assert '"por_servicio"' in modelo.mensaje and '"dia": 3.0' in modelo.mensaje
    assert c.post("/api/costos/alertas/999", json={"status": "resuelto"}).status_code == 404


def test_un_gasto_normal_no_es_anomalia(monkeypatch):
    monkeypatch.delenv("MONTHLY_BUDGETS_USD", raising=False)
    for i in range(1, 17):
        gasto(DIA.date() - timedelta(days=i), 0.20 + (i % 3) * 0.05)
    webhook = Webhook()
    assert avisar(monkeypatch, DIA, webhook) == "ok" and webhook.enviados == []


def test_el_presupuesto_avisa_al_80_y_al_100_una_vez_cada_uno(monkeypatch):
    monkeypatch.setenv("MONTHLY_BUDGETS_USD", "azure=5,aws=5")
    for d in range(1, 8):
        gasto(date(2026, 10, d), 0.60)  # 4.20 de 5: 84 %
    webhook = Webhook()

    assert avisar(monkeypatch, DIA, webhook) == "ok"
    texto = webhook.enviados[0][1]["attachments"][0]["content"]["body"][1]["text"]
    assert "AZURE llegó al 80 % de su presupuesto: 4.20 de 5.00" in texto and "AWS" not in texto

    assert avisar(monkeypatch, DIA + timedelta(hours=1), webhook) == "ok"
    assert len(webhook.enviados) == 1

    gasto(date(2026, 10, 8), 1.00)
    assert avisar(monkeypatch, DIA + timedelta(days=1), webhook) == "ok"
    assert "AZURE superó su presupuesto: 5.20" in webhook.enviados[1][1]["attachments"][0]["content"]["body"][1]["text"]


DISCORD = "https://discord.com/api/webhooks/1/SECRETO"


def reportar(monkeypatch, momento, webhook, url=DISCORD):
    from app.collectors import notify, report
    monkeypatch.setenv("NOTIFY_WEBHOOK_URL", url)
    monkeypatch.setattr(notify.requests, "post", webhook)
    # El job registra sus ejecuciones con la hora real: sin esta, la "primera ejecución" sería
    # la de hoy y el resultado dependería del día en que corren las pruebas.
    with db.session_scope() as s:
        if not s.scalar(select(func.count()).select_from(CollectorRun)):
            s.add(CollectorRun(collector="inventory", started_at=DIA, finished_at=DIA, status="ok", items=0, detail={}))
    return run.ejecutar("report", report.recolectar, contexto(momento))


def test_el_reporte_del_mes_va_a_discord_con_el_pdf_una_vez(monkeypatch):
    monkeypatch.setenv("MONTHLY_BUDGETS_USD", "azure=5,aws=5")
    sec = SecOps()
    sec.findings = [hallazgo_kv()]
    correr(findings, contexto(sec=sec))
    gasto(date(2026, 10, 8), 4.50)
    webhook = Webhook()

    # Antes del dia 4 los costos de octubre no estan cerrados.
    assert reportar(monkeypatch, datetime(2026, 11, 3, 6, tzinfo=timezone.utc), webhook) == "ok"
    assert webhook.enviados == []

    assert reportar(monkeypatch, datetime(2026, 11, 4, 6, tzinfo=timezone.utc), webhook) == "ok"
    _, cuerpo, archivos = webhook.enviados[0]
    assert cuerpo["embeds"][0]["title"].endswith("reporte de octubre 2026")
    assert "AZURE 4.50 de 5.00" in cuerpo["embeds"][0]["description"]
    nombre, pdf, tipo = archivos["files[0]"]
    assert (nombre, tipo) == ("reporte-2026-10.pdf", "application/pdf")
    assert pdf.startswith(b"%PDF-1.4") and b"Octubre 2026" in pdf and b"(Hallazgos abiertos hoy: 1)" in pdf

    assert reportar(monkeypatch, datetime(2026, 11, 5, 6, tzinfo=timezone.utc), webhook) == "ok"
    assert len(webhook.enviados) == 1


def test_el_reporte_no_se_envia_de_un_mes_sin_datos_y_a_teams_va_el_enlace(monkeypatch):
    webhook = Webhook()
    teams = "https://prod.westus.logic.azure.com/workflows/x?sig=SECRETO"
    # La primera ejecucion es de octubre: no hay reporte de septiembre.
    assert reportar(monkeypatch, DIA, webhook, teams) == "ok" and webhook.enviados == []

    assert reportar(monkeypatch, datetime(2026, 11, 4, 6, tzinfo=timezone.utc), webhook, teams) == "ok"
    _, cuerpo, archivos = webhook.enviados[0]
    assert archivos is None
    assert cuerpo["attachments"][0]["content"]["actions"][0]["url"].endswith("/#/plataforma/reportes")


def test_el_pdf_es_valido_aunque_el_texto_traiga_parentesis_y_tildes():
    from app.reports.pdf import Pdf
    p = Pdf()
    for i in range(80):  # obliga a una segunda pagina
        p.fila([(0, f"Fila {i} (año) \\ ñandú — ≥")])
    datos = p.bytes()
    assert b"/Count 2" in datos and "(año\\) \\\\ ñandú — ?".encode("cp1252") in datos
    # Cada entrada de la tabla xref apunta al inicio de su objeto.
    xref = int(datos.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
    filas = datos[xref:].split(b"\n")[3:]
    for numero, fila in enumerate(filas, 1):
        if not fila.endswith(b" n "):
            break
        assert datos[int(fila[:10]):].startswith(b"%d 0 obj" % numero)


def test_recurso_creado_a_mano_fuera_de_terraform_se_avisa_una_vez(monkeypatch):
    monkeypatch.delenv("MONTHLY_BUDGETS_USD", raising=False)
    antes = DIA - timedelta(days=10)
    with db.session_scope() as s:
        s.add(Account(uid="azure:sub/x", provider="azure", native_id="x", name="lab", first_seen=antes, last_seen=DIA))
        # Cuenta conectada en esta misma corrida: todo su inventario es "nuevo" y no cuenta.
        s.add(Account(uid="aws:account/1", provider="aws", native_id="1", name="nueva", first_seen=DIA, last_seen=DIA))
        s.flush()

        def recurso(nombre, cuenta="azure:sub/x", iac=False, creador="ana@contoso.test", visto=DIA):
            s.add(Resource(uid=f"{cuenta}/{nombre}", provider=cuenta.split(":")[0], account_uid=cuenta, name=nombre,
                           native_type="microsoft.storage/storageaccounts", in_iac_state=iac, created_by=creador,
                           first_seen=visto, last_seen=DIA))

        recurso("st-a-mano")
        recurso("st-terraform", iac=True)
        recurso("st-sin-estados", iac=None)
        recurso("st-automatizacion", creador=None)
        recurso("st-viejo", visto=DIA - timedelta(days=3))
        recurso("bucket-de-cuenta-nueva", cuenta="aws:account/1")
    webhook = Webhook()

    assert avisar(monkeypatch, DIA, webhook) == "ok"
    tarjeta = webhook.enviados[0][1]["attachments"][0]["content"]
    texto = tarjeta["body"][1]["text"]
    assert "**1 recurso(s) creados a mano fuera de Terraform**" in texto
    assert "- st-a-mano (storageaccounts) en lab, por ana@contoso.test" in texto
    assert tarjeta["actions"][0]["url"].endswith("/#/activos/inventario")

    assert avisar(monkeypatch, DIA + timedelta(hours=1), webhook) == "ok"
    assert len(webhook.enviados) == 1


def resumir(monkeypatch, momento, webhook, modelo=None):
    from app import llm
    from app.collectors import notify, semanal
    monkeypatch.setenv("NOTIFY_WEBHOOK_URL", DISCORD)
    monkeypatch.setattr(notify.requests, "post", webhook)
    llm.reiniciar(modelo)
    with db.session_scope() as s:
        if not s.scalar(select(func.count()).select_from(CollectorRun)):
            s.add(CollectorRun(collector="inventory", started_at=DIA, finished_at=DIA, status="ok", items=0, detail={}))
    try:
        return run.ejecutar("weekly", semanal.recolectar, contexto(momento))
    finally:
        llm.reiniciar(None)


def test_el_resumen_semanal_sale_una_vez_por_semana_con_las_cifras(monkeypatch):
    from app.db.models import Incident
    lunes = datetime(2026, 10, 19, 6, tzinfo=timezone.utc)
    for d in range(5, 19):
        gasto(date(2026, 10, d), 1.0 if d >= 12 else 0.5)  # 7.00 esta semana, 3.50 la anterior
    with db.session_scope() as s:
        s.add(Incident(key="k", source="alertmanager", cluster="lab", title="PodNotReady · boutique", severity="alta",
                       status="cerrado", closed_reason="ruido", alerts=[], opened_at=datetime(2026, 10, 15, tzinfo=timezone.utc),
                       last_alert_at=datetime(2026, 10, 15, tzinfo=timezone.utc), resolved_at=datetime(2026, 10, 15, 0, 20, tzinfo=timezone.utc),
                       diagnosis_status="listo", diagnosis_tools=[], feedback="correcto"))
    webhook = Webhook()

    # Menos de una semana de historia: nada.
    assert resumir(monkeypatch, DIA + timedelta(days=3), webhook) == "ok" and webhook.enviados == []

    assert resumir(monkeypatch, lunes, webhook) == "ok"
    embed = webhook.enviados[0][1]["embeds"][0]
    assert embed["title"].endswith("resumen de la semana del 12-10 al 18-10")
    assert "**Gasto:** 7.00 USD (+100 % contra la anterior)" in embed["description"]
    assert "**Incidentes:** 1 (0 siguen abiertos), diagnóstico correcto en 1 de 1 marcados" in embed["description"]

    # Otra corrida en la misma semana no lo repite; la semana siguiente, sí.
    assert resumir(monkeypatch, lunes + timedelta(days=2), webhook) == "ok" and len(webhook.enviados) == 1
    assert resumir(monkeypatch, lunes + timedelta(days=7), webhook) == "ok" and len(webhook.enviados) == 2


def test_el_resumen_semanal_lo_redacta_el_modelo_con_las_cifras(monkeypatch):
    from app.llm.base import Respuesta

    class Modelo:
        nombre, modelo = "f", "f"

        def generar(self, sistema, mensaje, **k):
            self.mensaje = mensaje
            return Respuesta(texto="- El gasto se duplicó.\n**Para esta semana:** revisar x", modelo="f")

    gasto(date(2026, 10, 14), 2.0)
    modelo, webhook = Modelo(), Webhook()
    assert resumir(monkeypatch, datetime(2026, 10, 19, 6, tzinfo=timezone.utc), webhook, modelo) == "ok"
    assert '"total_usd": 2.0' in modelo.mensaje
    assert webhook.enviados[0][1]["embeds"][0]["description"].startswith("- El gasto se duplicó.")


def test_solo_migrar_aplica_el_esquema_y_no_recolecta(monkeypatch):
    """El CD lo corre antes de desplegar el API (13-dic: el código nuevo llegó antes que su esquema)."""
    llamadas = []
    monkeypatch.setattr(run, "migrar", lambda: llamadas.append("migrar"))
    monkeypatch.setattr(run, "construir_contexto", lambda: llamadas.append("recolectar"))
    assert run.main(["--solo-migrar"]) == 0 and llamadas == ["migrar"]
