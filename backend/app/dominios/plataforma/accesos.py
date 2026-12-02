"""
Acceso temporal (fase 8.4, plan 13): una persona pide un perfil extra (área o equipo) por unas horas, un
administrador distinto lo aprueba y vence solo. Todo queda en la auditoría con quien pidió y quien aprobó.

El perfil concedido se suma al de sus grupos en `authz._acceso_de`, para el API, el chat y el panel por igual.
"""

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import acceso
from app.core.audit import auditar
from app.core.authz import Usuario, requiere
from app.db import engine as db
from app.db.models import AccessGrant as Concesion

router = APIRouter(tags=["plataforma"])

HORAS = (1, 4, 8, 24, 72)
MAX_PENDIENTES = 3  # por persona: pedir no es una forma de llenar la cola del aprobador
CACHE_S = 60
# Cuota mayor de IA por unas horas: multiplica el cupo por hora y por día de quien la pide.
CUOTAS = ("cuota:2", "cuota:5")

# [(oid, actor, perfil, vence)]. shortcut: en memoria con una réplica; pasar a almacén compartido si el API escala.
_cache: Optional[Tuple[float, List[Tuple[str, str, str, datetime]]]] = None
_lock = threading.Lock()


def _utc(d: Optional[datetime]) -> Optional[datetime]:
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def _olvidar() -> None:
    global _cache
    with _lock:
        _cache = None


def _aprobadas(ahora: datetime) -> List[Tuple[str, str, str, datetime]]:
    """Las concesiones aprobadas y sin vencer. Si la base falla, ninguna."""
    global _cache
    with _lock:
        if _cache is None or time.monotonic() - _cache[0] > CACHE_S:
            filas: List[Tuple[str, str, str, datetime]] = []
            try:
                with db.session_scope() as s:
                    filas = [(c.requested_oid, c.requested_by.lower(), c.profile, _utc(c.expires_at))
                             for c in s.scalars(select(Concesion).where(Concesion.status == "aprobado", Concesion.expires_at > ahora))]
            except Exception as exc:  # noqa: BLE001 — sin base, nadie gana acceso, pero nadie pierde el suyo
                print(f"[accesos] No se pudieron leer los accesos temporales: {exc}")
            _cache = (time.monotonic(), filas)
        return [f for f in _cache[1] if f[3] > ahora]


def vigentes(oid: Optional[str], ahora: Optional[datetime] = None) -> List[str]:
    """Los perfiles temporales aprobados y sin vencer de una persona."""
    if not oid or not db.is_configured():
        return []
    return [p for o, _, p, _ in _aprobadas(ahora or datetime.now(timezone.utc)) if o == oid and p not in CUOTAS]


def factor_de_cuota(actor: str, ahora: Optional[datetime] = None) -> int:
    """Por cuánto se multiplica el cupo de IA de una persona (1 sin cuota mayor vigente)."""
    if not actor or not db.is_configured():
        return 1
    return max([int(p.split(":")[1]) for _, a, p, _ in _aprobadas(ahora or datetime.now(timezone.utc))
                if a == actor.lower() and p in CUOTAS] or [1])


def _estado(c: Concesion, ahora: datetime) -> str:
    return "vencido" if c.status == "aprobado" and _utc(c.expires_at) <= ahora else c.status


def _a_dict(c: Concesion, ahora: datetime) -> Dict[str, Any]:
    return {"id": c.id, "requested_by": c.requested_by, "profile": c.profile, "hours": c.hours, "reason": c.reason,
            "status": _estado(c, ahora), "decided_by": c.decided_by, "created_at": _utc(c.created_at),
            "decided_at": _utc(c.decided_at), "expires_at": _utc(c.expires_at)}


def etiqueta(perfil: str) -> str:
    return f"cuota de IA ×{perfil[6:]}" if perfil in CUOTAS else perfil.replace(":", " ")


def por_aprobar(actor: str) -> List[Dict[str, Any]]:
    """Pendientes de *Mis pendientes* de un administrador: lo que espera su aprobación y no pidió él."""
    if not db.is_configured():
        return []
    with db.session_scope() as s:
        filas = s.scalars(select(Concesion).where(Concesion.status == "pendiente").order_by(Concesion.created_at)).all()
        return [{"type": "acceso", "title": f"{c.requested_by} pide {etiqueta(c.profile)} por {c.hours} h",
                 "why": "Acceso temporal esperando aprobación", "urgency": 2, "link": "#/plataforma/accesos",
                 "when": _utc(c.created_at).isoformat(), "detail": c.reason[:400]}
                for c in filas if c.requested_by.lower() != actor.lower()]


# ---------------------------------------------------------------- rutas


class Pedido(BaseModel):
    profile: str = Field(min_length=1, max_length=80)
    hours: int
    reason: str = Field(min_length=10, max_length=500)


def _aprobador(usuario: Usuario) -> bool:
    return usuario.acceso.completo and usuario.puede("administrador") and not usuario.viendo_como


def _exigir_base() -> None:
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Sin base de datos no hay accesos temporales.")


@router.get("/api/accesos")
def listar(usuario: Usuario = requiere("lector")):
    """Las solicitudes propias; un administrador ve también las de todos para aprobarlas."""
    if not db.is_configured():
        return {"configured": False, "items": [], "profiles": [], "quotas": [], "hours": list(HORAS), "approver": False}
    ahora, aprobador = datetime.now(timezone.utc), _aprobador(usuario)
    with db.session_scope() as s:
        q = select(Concesion).order_by(Concesion.created_at.desc()).limit(200)
        if not aprobador:
            q = q.where(Concesion.requested_oid == (usuario.oid or "-"))
        items = [_a_dict(c, ahora) for c in s.scalars(q)]
    return {"configured": True, "enabled": acceso.activo(), "approver": aprobador, "actor": usuario.actor,
            # Quien ya ve todo no tiene perfiles que pedir, pero sí una cuota mayor de IA.
            "profiles": acceso.perfiles_disponibles() if acceso.activo() and not usuario.acceso.completo else [],
            "quotas": list(CUOTAS), "hours": list(HORAS), "items": items}


@router.post("/api/accesos", status_code=201)
def pedir(req: Pedido, usuario: Usuario = requiere("lector")):
    _exigir_base()
    if not usuario.oid:
        raise HTTPException(status_code=400, detail="Tu sesión no trae un identificador de Entra ID.")
    if req.hours not in HORAS:
        raise HTTPException(status_code=400, detail=f"Las horas tienen que ser una de {', '.join(map(str, HORAS))}.")
    if req.profile not in CUOTAS:
        if not acceso.activo():
            raise HTTPException(status_code=409, detail="Los perfiles por área no están encendidos: todos ven todo.")
        if usuario.acceso.completo:
            raise HTTPException(status_code=400, detail="Ya ves todo: no necesitas un acceso temporal.")
        if req.profile not in acceso.perfiles_disponibles():
            raise HTTPException(status_code=400, detail="Ese perfil no existe.")
        if req.profile in usuario.acceso.perfiles or req.profile.partition(":")[2] in usuario.acceso.equipos:
            raise HTTPException(status_code=400, detail="Ese perfil ya lo tienes.")
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        mias = s.scalars(select(Concesion).where(Concesion.requested_oid == usuario.oid, Concesion.status == "pendiente")).all()
        if len(mias) >= MAX_PENDIENTES:
            raise HTTPException(status_code=429, detail=f"Ya tienes {MAX_PENDIENTES} solicitudes esperando aprobación.")
        if any(c.profile == req.profile for c in mias):
            raise HTTPException(status_code=409, detail="Ya pediste ese perfil y espera aprobación.")
        c = Concesion(requested_by=usuario.actor, requested_oid=usuario.oid, profile=req.profile, hours=req.hours,
                      reason=req.reason.strip(), status="pendiente", created_at=ahora)
        s.add(c)
        s.flush()
        resultado = _a_dict(c, ahora)
    auditar(usuario, "acceso.pedir", str(resultado["id"]), {"perfil": req.profile, "horas": req.hours, "motivo": resultado["reason"]})
    return resultado


def _decidir(id_: int, usuario: Usuario, accion: str) -> Dict[str, Any]:
    _exigir_base()
    if not _aprobador(usuario):
        raise HTTPException(status_code=403, detail="Aprueba un administrador.")
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        c = s.get(Concesion, id_)
        if c is None:
            raise HTTPException(status_code=404, detail="No existe esa solicitud.")
        esperado = "aprobado" if accion == "revocar" else "pendiente"
        if _estado(c, ahora) != esperado:
            raise HTTPException(status_code=409, detail=f"La solicitud está {_estado(c, ahora)}.")
        # Separación de funciones: nadie aprueba lo suyo.
        if accion == "aprobar" and (c.requested_by.lower() == usuario.actor.lower() or (usuario.oid and c.requested_oid == usuario.oid)):
            raise HTTPException(status_code=403, detail="No puedes aprobar tu propia solicitud.")
        c.status = {"aprobar": "aprobado", "rechazar": "rechazado", "revocar": "revocado"}[accion]
        c.decided_by, c.decided_at = usuario.actor, ahora
        if accion == "aprobar":
            c.expires_at = ahora + timedelta(hours=c.hours)  # las horas cuentan desde que se aprueba
        elif accion == "revocar":
            c.expires_at = ahora
        resultado = _a_dict(c, ahora)
    _olvidar()
    auditar(usuario, f"acceso.{accion}", str(id_), {"solicitante": resultado["requested_by"], "perfil": resultado["profile"],
                                                     "horas": resultado["hours"], "vence": resultado["expires_at"]})
    return resultado


@router.post("/api/accesos/{id_}/aprobar")
def aprobar(id_: int, usuario: Usuario = requiere("administrador")):
    return _decidir(id_, usuario, "aprobar")


@router.post("/api/accesos/{id_}/rechazar")
def rechazar(id_: int, usuario: Usuario = requiere("administrador")):
    return _decidir(id_, usuario, "rechazar")


@router.post("/api/accesos/{id_}/revocar")
def revocar(id_: int, usuario: Usuario = requiere("administrador")):
    return _decidir(id_, usuario, "revocar")
