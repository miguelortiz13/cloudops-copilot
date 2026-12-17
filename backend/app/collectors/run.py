"""
Job diario de recoleccion (Container Apps Job, ADR 0007).

    python -m app.collectors.run                 # todos
    python -m app.collectors.run --only costs    # uno o varios, separados por coma

Orden: migraciones -> inventario (Azure y, si estan configurados, AWS y los clusteres de
Kubernetes con agente) -> clasificacion ISO
(costos de AWS despues de los de Azure) -> costos -> hallazgos -> KPIs -> cache de la
vision general de costos -> vistas precalculadas para el panel (app/readmodel) -> reporte
mensual (app/collectors/report.py) -> resumen semanal (app/collectors/semanal.py) -> avisos (app/collectors/notify.py). Cada
recolector corre en su propia transaccion y deja su ejecucion en
`collector_runs`: un fallo en costos no impide guardar el inventario. El codigo
de salida es 1 si alguno termino en error, para que Container Apps lo marque
como fallido.

Toda la ejecucion abre la base una sola vez al dia: es la ventana que el
presupuesto del cupo gratuito asume (docs/plan/05-infraestructura.md).
"""

import argparse
import sys
import time
import traceback
from datetime import timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.collectors import classification, costs, findings, inventory, kpis, notify, report, semanal
from app.collectors.common import Contexto, Resultado, ahora
from app.db import engine as db
from app.db.models import CollectorRun

def precalentar_costos_en_vivo(ctx: Contexto, session) -> Resultado:
    """
    Deja lista la cache de la vision general de costos (consulta en vivo a Cost
    Management) y la vision ya armada en el almacenamiento compartido con el
    API. Asi el API no precarga en cada arranque en frio ni hace esperar al
    usuario.
    """
    from app.readmodel import cache
    from app.services.cost_overview_service import CostOverviewService

    r = ctx.cost.warm(ctx.subscription_ids, pace_seconds=2.5)
    faltan = len(ctx.subscription_ids) - (r.get("covered") or 0)
    # Con los costos ya en cache, la vision general sale sin esperar: se deja
    # armada para la vista por defecto (todas las suscripciones).
    try:
        cache.guardar(cache.clave("cost_overview", subscriptions=""), CostOverviewService(ctx.azure, ctx.cost).build())
        vision = True
    except Exception as exc:  # sin la vision armada, el API la arma en la primera visita
        print(f"[recolector] Vision general de costos no precalculada: {exc}")
        vision = False
    return Resultado(items=r.get("covered") or 0, status="parcial" if faltan or not vision else "ok",
                     detail={"subscriptions": len(ctx.subscription_ids), "recovered_on_retry": r.get("recovered_on_retry"),
                             "overview": vision})


def _contexto_aws(ctx: Contexto) -> Contexto:
    from app.providers.aws.provider import AwsProvider

    # Los estados de Terraform los lee la plataforma (Azure Storage): los de AWS
    # salen del mismo índice, por ARN.
    tfstate = getattr(ctx.proveedor, "_tfstate", None)
    proveedor = AwsProvider.desde_entorno(estados=tfstate.get_index if tfstate else None)
    cuentas = proveedor.cuentas()
    if not cuentas:
        raise RuntimeError("La identidad no ve ninguna cuenta de AWS.")
    return Contexto(azure=None, inventory=None, cost=None, secops=None, momento=ctx.momento,
                    proveedor=proveedor, cuentas=cuentas)


def inventario_aws(ctx: Contexto, session) -> Resultado:
    """
    Inventario de AWS con el mismo recolector, sobre su propio proveedor y
    cuentas. Va en su propia ejecucion: si AWS falla, Azure no se entera.
    """
    aws = _contexto_aws(ctx)
    resultado = inventory.recolectar(aws, session)
    resultado.detail["identity"] = aws.proveedor.identidad
    return resultado


def costos_aws(ctx: Contexto, session) -> Resultado:
    """Costos de AWS desde el export FOCUS (Athena), en su propia ejecucion."""
    from app.providers.base import Capacidad

    aws = _contexto_aws(ctx)
    if Capacidad.COSTOS not in aws.proveedor.capacidades():
        return Resultado(status="parcial", detail={"covered_accounts": [], "reason": "Export de costos no configurado."})
    if not aws.proveedor.export_entregado():
        # La primera entrega tarda hasta 24 h: sin dato todavia, no es un fallo del job.
        return Resultado(status="parcial", detail={"covered_accounts": [],
                                                   "reason": "El export de costos todavia no entrego datos."})
    # AWS reajusta el mes anterior hasta emitir la factura (primeros dias del mes): se relee entero, no solo 7 dias.
    hoy = ctx.momento.date()
    mes_anterior = (hoy.replace(day=1) - timedelta(days=1)).replace(day=1)
    resultado = costs.recolectar(aws, session, nombre="costs_aws", fuente="export",
                                 ventana_movil=max(costs.DIAS_MOVILES, (hoy - mes_anterior).days))
    if resultado.items == 0:
        # El export entregó archivos y la consulta no devolvió ni una fila: algo no lee los datos (pasó con la tabla de
        # Glue en mayúsculas). Una cuenta con gasto cero también trae filas de uso.
        from app.dominios.costos import servicio as eventos_de_costo
        eventos_de_costo.registrar(session, f"export_vacio:aws:{hoy:%Y-%m}", {
            "kind": "export_vacio", "provider": "aws", "account_uid": None, "day": hoy, "amount": 0.0, "reference": None,
            "title": "El export de costos de AWS entrega archivos, pero la consulta no devuelve filas"}, ctx.momento)
        return Resultado(status="parcial", items=0, detail={**resultado.detail, "reason": "Export con archivos y sin filas"})
    return resultado


def hallazgos_aws(ctx: Contexto, session) -> Resultado:
    """Reglas AWS del catalogo en su propia ejecucion: una falla de AWS no toca los hallazgos de Azure."""
    return findings.recolectar(_contexto_aws(ctx), session)


def _contexto_k8s(ctx: Contexto) -> Optional[Contexto]:
    """Clústeres con foto de las últimas 24 h (app/providers/kubernetes); None si no hay ninguno."""
    from app.providers.kubernetes import KubernetesProvider

    proveedor = KubernetesProvider.desde_entorno(ctx.momento)
    cuentas = proveedor.cuentas()
    if not cuentas:
        return None
    return Contexto(azure=None, inventory=None, cost=None, secops=None, momento=ctx.momento,
                    proveedor=proveedor, cuentas=cuentas)


SIN_FOTO = Resultado(status="parcial", detail={"reason": "Ningún clúster tiene una foto de las últimas 24 h."})


def inventario_k8s(ctx: Contexto, session) -> Resultado:
    """Clústeres, nodos y cargas de los clústeres con agente, en su propia ejecución."""
    k8s = _contexto_k8s(ctx)
    return inventory.recolectar(k8s, session) if k8s else SIN_FOTO


def hallazgos_k8s(ctx: Contexto, session) -> Resultado:
    """Reglas k8s.* del catálogo sobre las cargas de cada clúster."""
    k8s = _contexto_k8s(ctx)
    return findings.recolectar(k8s, session) if k8s else SIN_FOTO


def precalcular_vistas(ctx: Contexto, session) -> Resultado:
    """Deja las vistas por defecto del panel en la cache compartida (app/readmodel)."""
    from app.readmodel.service import precalentar

    return Resultado(items=precalentar(session))


def _drift(ctx: Contexto, session) -> Resultado:
    from app.dominios.activos import drift
    return drift.recolectar(ctx, session)


def _conocimiento(ctx: Contexto, session) -> Resultado:
    from app.ai import conocimiento
    return conocimiento.recolectar(ctx, session)


def _respaldo(ctx: Contexto, session) -> Resultado:
    from app.dominios.operacion import respaldo
    return respaldo.recolectar(ctx, session)


def _stacks(ctx: Contexto, session) -> Resultado:
    from app.dominios.activos import stacks
    cuenta = stacks.verificar()
    return Resultado(items=sum(cuenta.values()), detail=cuenta)


RECOLECTORES: Dict[str, Callable] = {
    "inventory": inventory.recolectar,
    "inventory_aws": inventario_aws,
    "inventory_kubernetes": inventario_k8s,
    # Drift de Terraform (app/dominios/activos/drift.py): después del inventario, con el mismo índice de estados.
    "drift": _drift,
    "classification": classification.recolectar,
    "costs": costs.recolectar,
    "costs_aws": costos_aws,
    # Postura de respaldo (fase 10.2, plan 16): antes de hallazgos, que abre las reglas dr.* con ella y el BIA.
    "respaldo": _respaldo,
    "findings": findings.recolectar,
    "findings_aws": hallazgos_aws,
    "findings_kubernetes": hallazgos_k8s,
    "kpis": kpis.recolectar,
    "costcache": precalentar_costos_en_vivo,
    "readmodel": precalcular_vistas,
    # Reporte ejecutivo del mes anterior, una vez por mes (app/collectors/report.py).
    "report": report.recolectar,
    # Resumen de la semana anterior, en la primera corrida de cada semana (app/collectors/semanal.py).
    "weekly": semanal.recolectar,
    # Base de conocimiento de la IA (app/ai/conocimiento.py): reindexa lo que cambió (incidentes resueltos, excepciones).
    "knowledge": _conocimiento,
    # Ciclo de vida de los stacks pedidos en el panel (fase 9.5): después del inventario y los costos.
    "stacks": _stacks,
    # Al final: avisa de lo que dejaron los pasos anteriores de esta misma corrida.
    "notify": notify.recolectar,
}

# Reanudar una base serverless pausada puede tardar; el job tiene tiempo.
ESPERA_BASE_SEGUNDOS = 240


def migrar() -> None:
    from alembic import command
    from alembic.config import Config

    backend = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    command.upgrade(cfg, "head")


def ejecutar(nombre: str, funcion: Callable, ctx: Contexto) -> str:
    """Corre un recolector registrando inicio, fin y resultado."""
    with db.session_scope(ESPERA_BASE_SEGUNDOS) as s:
        corrida = CollectorRun(collector=nombre, started_at=ahora(), status="en_curso", items=0, detail={})
        s.add(corrida)
        s.flush()
        corrida_id = corrida.id

    inicio = time.monotonic()
    try:
        with db.session_scope(ESPERA_BASE_SEGUNDOS) as s:
            resultado: Resultado = funcion(ctx, s)
        estado, items, detalle, error = resultado.status, resultado.items, resultado.detail, None
    except Exception as exc:
        traceback.print_exc()
        estado, items, detalle, error = "error", 0, {}, f"{type(exc).__name__}: {exc}"[:4000]

    detalle = {**detalle, "seconds": round(time.monotonic() - inicio, 1)}
    with db.session_scope(ESPERA_BASE_SEGUNDOS) as s:
        corrida = s.get(CollectorRun, corrida_id)
        corrida.finished_at, corrida.status, corrida.items = ahora(), estado, items
        corrida.detail, corrida.error = detalle, error
    print(f"[recolector] {nombre}: {estado} ({items} elementos) {detalle}{' - ' + error if error else ''}")
    return estado


def construir_contexto() -> Contexto:
    """
    El proveedor configurado (hoy Azure) y sus cuentas. Los recolectores del
    modelo canonico solo usan `proveedor` y `cuentas`; los servicios quedan para
    los pasos propios de Azure (KPIs de gobernanza y cache de costos del panel).
    """
    from app.providers.azure import AzureClient
    from app.providers.azure.provider import AzureProvider

    azure = AzureClient()
    if not azure.azure_connected:
        raise RuntimeError("Sin conexion autenticada con Azure.")
    proveedor = AzureProvider.desde_cliente(azure)
    cuentas = proveedor.cuentas()
    if not cuentas:
        raise RuntimeError("La identidad no ve ninguna suscripcion.")
    return Contexto(
        azure=azure, inventory=proveedor._inventory, cost=proveedor._cost, secops=proveedor._secops,
        subscription_ids=[c.native_id for c in cuentas],
        subscription_names={c.native_id: c.name for c in cuentas},
        proveedor=proveedor, cuentas=cuentas,
    )


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description="Recolectores de CloudOps Copilot")
    parser.add_argument("--only", default="", help="Recolectores separados por coma: " + ",".join(RECOLECTORES))
    parser.add_argument("--skip-migrations", action="store_true")
    # El CD lo corre con la imagen nueva antes de desplegar el API: el código no llega antes que su esquema.
    parser.add_argument("--solo-migrar", action="store_true", help="Aplica las migraciones y termina, sin recolectar")
    args = parser.parse_args(argv)
    from app.core import ajustes
    ajustes.aplicar_a_config()  # tags y topes del modelo guardados en Plataforma → Ajustes

    from app.providers.aws.provider import AwsProvider

    from app.providers.kubernetes import KubernetesProvider

    opcionales = {"_aws": AwsProvider.configurado(), "_kubernetes": KubernetesProvider.configurado()}
    por_defecto = [n for n in RECOLECTORES if all(not n.endswith(sufijo) or activo for sufijo, activo in opcionales.items())]
    elegidos = [n.strip() for n in args.only.split(",") if n.strip()] or por_defecto
    desconocidos = [n for n in elegidos if n not in RECOLECTORES]
    if desconocidos:
        parser.error(f"Recolectores desconocidos: {', '.join(desconocidos)}")

    if not db.is_configured():
        print("[recolector] Sin base de datos configurada (DB_SERVER/DB_NAME o DATABASE_URL).")
        return 2
    # Despierta la base una vez y espera a que este disponible.
    db.connect(ESPERA_BASE_SEGUNDOS).close()
    if not args.skip_migrations:
        migrar()
    if args.solo_migrar:
        print("[recolector] Migraciones aplicadas; no se recolecta (--solo-migrar).")
        return 0

    ctx = construir_contexto()
    print(f"[recolector] {len(ctx.subscription_ids)} suscripcion(es): {', '.join(elegidos)}")
    estados = [ejecutar(n, RECOLECTORES[n], ctx) for n in elegidos]
    from app.collectors import vigia
    vigia.marcar("con errores" if "error" in estados else "ok")  # k8s-watch avisa si deja de correr
    return 1 if "error" in estados else 0


if __name__ == "__main__":
    sys.exit(main())
