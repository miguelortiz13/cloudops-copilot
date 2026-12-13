"""
Vistas que leen de la base: historia de costos, KPIs, gestion de hallazgos e
inventario multinube.

Responden desde la cache que deja el recolector (ver app/readmodel). Sin base,
o con la base pausada por haber agotado el cupo gratuito del mes, responden 503
y el panel vuelve a las vistas en vivo.
"""

import csv
import io
from datetime import date, timedelta
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.audit import auditar
from app.core.authz import Usuario, requiere
from app.db import engine as db
from app.readmodel import queries, service

router = APIRouter(tags=["history"])


def _no_disponible(exc: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Historia no disponible: {exc}")


def _guardia():
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Historia no disponible: la base de datos no está configurada.")


def _cuentas_del_filtro(accounts: Optional[str]) -> Optional[List[str]]:
    """uids del filtro del panel ("azure:sub/...,aws:account/..."); vacío = todas."""
    cuentas = [c.strip() for c in (accounts or "").split(",") if c.strip()]
    if len(cuentas) > 500 or any(len(c) > 200 for c in cuentas):
        raise HTTPException(status_code=400, detail="Filtro de cuentas inválido.")
    return cuentas or None


@router.get("/api/accounts")
def accounts(usuario: Usuario = requiere("lector")):
    """Cuentas de todas las nubes para el filtro del panel (precalculado); un equipo, solo las que tienen algo suyo."""
    if not db.is_configured():
        return {"configured": False, "providers": [], "accounts": []}
    try:
        todas = service.cuentas()
        if usuario.alcance is None:
            return todas
        suyas = {r["account_uid"] for r in service.inventario_multinube()["resources"] if usuario.alcance.recurso(r)}
        cuentas = [c for c in todas["accounts"] if c["uid"] in suyas]
        nubes = {c["provider"] for c in cuentas}
        return {**todas, "accounts": cuentas, "providers": [p for p in todas["providers"] if p["name"] in nubes]}
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


@router.get("/api/history/costs")
def history_costs(period: str = "30d", accounts: Optional[str] = None):
    _guardia()
    try:
        return service.costos(period, _cuentas_del_filtro(accounts))
    except queries.PeriodoInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


@router.get("/api/history/kpis")
def history_kpis(days: int = queries.DIAS_KPI_POR_DEFECTO):
    _guardia()
    if not 7 <= days <= 400:
        raise HTTPException(status_code=400, detail="days debe estar entre 7 y 400.")
    try:
        return service.kpis(days)
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


ESTADOS = {"activos": ("abierto", "asumido"), "aceptado": ("aceptado",), "resuelto": ("resuelto",), "abierto": ("abierto",),
           "asumido": ("asumido",)}


@router.get("/api/findings")
def list_findings(accounts: Optional[str] = None,
                  estado: str = Query(default="todos", pattern="^(todos|activos|abierto|asumido|aceptado|resuelto)$"),
                  pagina: int = Query(default=1, ge=1), por_pagina: int = Query(default=100, ge=1, le=500),
                  usuario: Usuario = requiere("lector")):
    """
    Hallazgos gestionados, filtrados y paginados en el servidor (plan 15, A2): con miles, la lista completa eran varios MB.
    Los conteos por estado y los que vencen pronto son del alcance y del filtro de cuentas, no de la página.
    """
    _guardia()
    try:
        datos = service.hallazgos_de(usuario.alcance)
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)
    cuentas = set(_cuentas_del_filtro(accounts) or [])
    todos = [h for h in datos["items"] if not cuentas or h["account_uid"] in cuentas]
    conteo: Dict[str, int] = {}
    for h in todos:
        conteo[h["status"]] = conteo.get(h["status"], 0) + 1
    limite = (date.today() + timedelta(days=14)).isoformat()
    pronto = sum(1 for h in todos if h["status"] == "aceptado" and h.get("accepted_until") and str(h["accepted_until"])[:10] <= limite)
    elegidos = todos if estado == "todos" else [h for h in todos if h["status"] in ESTADOS[estado]]
    inicio = (pagina - 1) * por_pagina
    return {**{k: v for k, v in datos.items() if k != "items"}, "items": elegidos[inicio:inicio + por_pagina], "total": len(elegidos),
            "by_status": conteo, "expiring_soon": pronto, "page": pagina, "per_page": por_pagina}


@router.get("/api/findings/{finding_id}/events")
def finding_events(finding_id: int, usuario: Usuario = requiere("lector")):
    _guardia()
    try:
        if usuario.alcance is not None and finding_id not in {h["id"] for h in service.hallazgos_de(usuario.alcance)["items"]}:
            raise HTTPException(status_code=404, detail="No existe ese hallazgo.")
        return service.eventos(finding_id)
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


class CambioDeEstado(BaseModel):
    status: Literal["abierto", "asumido", "aceptado"]
    note: Optional[str] = Field(default=None, max_length=2000)
    accepted_until: Optional[date] = None
    owner: Optional[str] = Field(default=None, max_length=320)


@router.post("/api/findings/{finding_id}/status")
def change_finding_status(finding_id: int, body: CambioDeEstado, usuario: Usuario = requiere("operador")):
    _guardia()
    try:
        resultado = service.cambiar_estado(finding_id, body.status, usuario.actor, body.note, body.accepted_until, body.owner)
        auditar(usuario, "hallazgo.estado", objetivo=resultado["resource_uid"], detalle={
            "finding_id": finding_id, "rule": resultado["rule_id"], "status": body.status,
            "accepted_until": body.accepted_until, "note": body.note})
        return resultado
    except service.CambioInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


@router.get("/api/inventory/report")
def inventory_report(accounts: Optional[str] = None):
    """
    Inventario de todas las nubes por cuenta, tipo y región, con gasto y cobertura de Terraform (precalculado). Sin la
    lista de recursos (está en /api/activos/recursos y en el CSV); con `accounts`, solo esas cuentas.
    """
    from app.readmodel import inventario

    _guardia()
    try:
        return inventario.para_el_panel(service.inventario_multinube(), set(_cuentas_del_filtro(accounts) or []))
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)


COLUMNAS_INVENTARIO = (
    ("provider", "Nube"), ("account", "Cuenta"), ("name", "Recurso"), ("type", "Tipo"), ("native_type", "Tipo nativo"),
    ("region", "Región"), ("group", "Grupo"), ("environment", "Ambiente"), ("classification", "Clasificación"),
    ("cost_30d", "Gasto 30 días"), ("currency", "Moneda"), ("in_iac", "En Terraform"), ("created_by", "Creado por"),
    ("first_seen", "Visto desde"), ("uid", "Identificador"),
)


@router.get("/api/inventory/report/export")
def inventory_report_export(accounts: Optional[str] = None):
    """El reporte de inventario en CSV (UTF-8 con BOM para que Excel respete las tildes), con el filtro del panel."""
    _guardia()
    cuentas = _cuentas_del_filtro(accounts)
    try:
        datos = service.inventario_multinube()
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)
    salida = io.StringIO()
    salida.write("\ufeff")
    escritor = csv.writer(salida)
    escritor.writerow([titulo for _, titulo in COLUMNAS_INVENTARIO])
    for r in datos["resources"]:
        if cuentas and r["account_uid"] not in cuentas:
            continue
        v = [r.get(campo) for campo, _ in COLUMNAS_INVENTARIO]
        escritor.writerow(["Sí" if x is True else "No" if x is False else "" if x is None else x for x in v])
    return StreamingResponse(iter([salida.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="inventario-multinube.csv"'})


@router.get("/api/reports/monthly")
def monthly_report(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                   bloques: Optional[str] = Query(default=None, max_length=100, description="costos,seguridad,…; vacío = todos"),
                   narrar: bool = False, usuario: Usuario = requiere("lector")):
    """
    Reporte ejecutivo del mes `month` (AAAA-MM) en PDF, con los bloques pedidos; con `narrar`, la IA escribe dos o
    tres frases por bloque con las cifras del reporte. El job envía el del mes anterior solo, completo.
    """
    from app import llm
    from app.llm.limits import exigir_cupo
    from app.reports import mensual

    _guardia()
    try:
        elegidos = mensual.bloques_de(bloques)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    # Cada perfil recibe solo los bloques de los dominios que ve.
    elegidos = tuple(b for b in elegidos if usuario.acceso.ve(mensual.DOMINIO[b]) or b == "plataforma")
    if not elegidos:
        raise HTTPException(status_code=403, detail="Tu perfil no incluye esos bloques.")
    if narrar and not llm.disponible():
        raise HTTPException(status_code=503, detail="No hay un modelo de lenguaje configurado para narrar el reporte.")
    mes = date.fromisoformat(f"{month}-01")
    try:
        with db.session_scope() as s:
            d = mensual.datos(s, mes)
    except db.DatabaseUnavailable as exc:
        raise _no_disponible(exc)
    narracion = None
    if narrar:
        exigir_cupo(usuario.actor)
        narracion = mensual.narrar(d, elegidos, usuario.actor)
    contenido = mensual.pdf(d, date.today(), elegidos, narracion)
    return Response(contenido, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="reporte-{month}.pdf"'})
