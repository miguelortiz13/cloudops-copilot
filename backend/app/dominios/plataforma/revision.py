"""
Revisión trimestral de accesos (fase 8.4, plan 13): quién tiene qué perfil, para que cada área lo confirme.

- La membresía sale de Entra ID (Microsoft Graph, permiso `GroupMember.Read.All` de la identidad del API) para los
  grupos de rol, de área y de equipo; se suman los accesos temporales vigentes y los tokens MCP con perfil.
- Confirma un administrador o un miembro del mismo grupo, nunca sobre sí mismo. "Quitar" no toca Entra ID: la membresía
  la define Terraform, así que queda como pendiente del administrador hasta que la persona sale del grupo.
- Cada decisión queda en la auditoría (`acceso.revision.confirmado` o `.quitar`).
"""

import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import acceso
from app.core.audit import auditar
from app.core.authz import Usuario, grupos_por_rol, requiere
from app.db import engine as db
from app.db.models import AccessReview as Revision
from app.dominios.plataforma import accesos

router = APIRouter(tags=["plataforma"])

GRAPH = "https://graph.microsoft.com/v1.0"
CACHE_S = 600
_cache: Optional[Tuple[float, Dict[str, List[Dict[str, str]]], Optional[str]]] = None
_lock = threading.Lock()


def trimestre(ahora: Optional[datetime] = None) -> str:
    ahora = ahora or datetime.now(timezone.utc)
    return f"{ahora.year}-T{(ahora.month - 1) // 3 + 1}"


def grupos() -> Dict[str, str]:
    """perfil (rol:x, area:x, equipo:x) → object id del grupo de Entra ID."""
    salida = {f"rol:{r}": g for g, r in grupos_por_rol().items()}
    salida.update({f"area:{a}": g for g, a in acceso._json_del_entorno("AUTHZ_AREAS").items() if a in acceso.AREAS})
    salida.update({f"equipo:{e.get('name')}": g for g, e in acceso._json_del_entorno("AUTHZ_TEAMS").items() if isinstance(e, dict)})
    return salida


def _miembros(grupo: str) -> List[Dict[str, str]]:
    from azure.identity import DefaultAzureCredential

    token = DefaultAzureCredential(managed_identity_client_id=os.getenv("AZURE_MANAGED_IDENTITY_CLIENT_ID") or None).get_token(
        "https://graph.microsoft.com/.default").token
    url, salida = f"{GRAPH}/groups/{grupo}/members?$select=id,displayName,userPrincipalName&$top=999", []
    while url:
        r = requests.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"Graph respondió {r.status_code}" + (": falta el permiso GroupMember.Read.All" if r.status_code == 403 else ""))
        datos = r.json()
        salida += [{"oid": m["id"], "name": m.get("displayName") or "", "upn": m.get("userPrincipalName") or ""} for m in datos.get("value", [])]
        url = datos.get("@odata.nextLink")
    return salida


def membresia() -> Tuple[Dict[str, List[Dict[str, str]]], Optional[str]]:
    """perfil → miembros, y el error si Entra ID no respondió (10 minutos en caché)."""
    global _cache
    with _lock:
        if _cache is None or time.monotonic() - _cache[0] > CACHE_S:
            mapa, error = {}, None
            try:
                for perfil, grupo in grupos().items():
                    mapa[perfil] = _miembros(grupo)
            except Exception as exc:  # noqa: BLE001 — sin Graph, la revisión sigue con lo temporal y los tokens
                error, mapa = f"No se pudo leer Entra ID: {str(exc)[:200]}", {}
            _cache = (time.monotonic(), mapa, error)
        return _cache[1], _cache[2]


def _olvidar() -> None:
    global _cache
    with _lock:
        _cache = None


def puede_revisar(usuario: Usuario, perfil: str, miembros: Dict[str, List[Dict[str, str]]]) -> bool:
    """Un administrador, o un miembro del grupo (no un acceso temporal) para su propio grupo de área o equipo."""
    if usuario.viendo_como:
        return False
    if usuario.acceso.completo:
        return usuario.puede("administrador")
    return not perfil.startswith("rol:") and any(m["oid"] == usuario.oid for m in miembros.get(perfil, []))


def _decisiones(t: str) -> Dict[Tuple[str, str], Revision]:
    with db.session_scope() as s:
        filas = list(s.scalars(select(Revision).where(Revision.quarter == t)))
        for f in filas:
            s.expunge(f)
    return {(f.profile, f.member_oid): f for f in filas}


@router.get("/api/accesos/revision")
def ver(usuario: Usuario = requiere("lector")):
    if not db.is_configured():
        return {"configured": False, "quarter": trimestre(), "profiles": []}
    t, ahora = trimestre(), datetime.now(timezone.utc)
    miembros, error = membresia()
    decisiones = _decisiones(t)
    from app.dominios.plataforma import mcp

    tokens = [x for x in mcp._leer() if x.get("perfil") and not x["revocado"] and x["vence"] > ahora.isoformat()]
    temporales = [(a, p, v) for _, a, p, v in accesos._aprobadas(ahora) if p not in accesos.CUOTAS]
    salida = []
    for perfil in sorted(set(grupos()) | set(miembros)):
        if not puede_revisar(usuario, perfil, miembros):
            continue
        filas = []
        for m in miembros.get(perfil, []):
            d = decisiones.get((perfil, m["oid"]))
            filas.append({**m, "decision": d.decision if d else None, "decided_by": d.decided_by if d else None,
                          "note": d.note if d else None, "self": m["oid"] == usuario.oid})
        salida.append({"profile": perfil, "members": filas,
                       "temporary": [{"who": a, "expires_at": v} for a, p, v in temporales if p == perfil],
                       "mcp_tokens": [{"name": x["nombre"], "issued_by": x["creado_por"], "expires_at": x["vence"]}
                                      for x in tokens if x["perfil"] == perfil]})
    return {"configured": True, "quarter": t, "graph_error": error, "profiles": salida}


class Decision(BaseModel):
    profile: str = Field(max_length=80)
    member_oid: str = Field(max_length=64)
    decision: str = Field(pattern="^(confirmado|quitar)$")
    note: Optional[str] = Field(default=None, max_length=300)


@router.post("/api/accesos/revision")
def decidir(req: Decision, usuario: Usuario = requiere("lector")):
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Sin base de datos no hay revisión de accesos.")
    miembros, error = membresia()
    if error:
        raise HTTPException(status_code=503, detail=error)
    if not puede_revisar(usuario, req.profile, miembros):
        raise HTTPException(status_code=403, detail="Revisa un administrador o alguien del mismo grupo.")
    m = next((x for x in miembros.get(req.profile, []) if x["oid"] == req.member_oid), None)
    if m is None:
        raise HTTPException(status_code=404, detail="Esa persona no está en el grupo.")
    if req.member_oid == usuario.oid:
        raise HTTPException(status_code=403, detail="Nadie confirma su propio acceso.")
    t, ahora = trimestre(), datetime.now(timezone.utc)
    with db.session_scope() as s:
        f = s.scalars(select(Revision).where(Revision.quarter == t, Revision.profile == req.profile,
                                             Revision.member_oid == req.member_oid)).first()
        if f is None:
            f = Revision(quarter=t, profile=req.profile, member_oid=req.member_oid)
            s.add(f)
        f.member_name, f.decision, f.note = (m["upn"] or m["name"])[:320], req.decision, (req.note or "").strip()[:300] or None
        f.decided_by, f.decided_at = usuario.actor, ahora
    auditar(usuario, f"acceso.revision.{req.decision}", f"{req.profile}:{m['upn'] or m['oid']}", {"trimestre": t, "nota": req.note})
    return {"quarter": t, "profile": req.profile, "member_oid": req.member_oid, "decision": req.decision, "decided_by": usuario.actor}


def pendientes(usuario: Usuario) -> List[Dict[str, Any]]:
    """*Mis pendientes*: lo que falta revisar este trimestre y, al administrador, a quién hay que sacar de un grupo."""
    if not db.is_configured() or usuario.viendo_como or not grupos():
        return []
    miembros, error = membresia()
    if error:
        return []
    t = trimestre()
    decisiones = _decisiones(t)
    faltan = sum(1 for perfil, ms in miembros.items() if puede_revisar(usuario, perfil, miembros)
                 for m in ms if m["oid"] != usuario.oid and (perfil, m["oid"]) not in decisiones)
    items = []
    if faltan:
        ultimo_mes = datetime.now(timezone.utc).month % 3 == 0
        items.append({"type": "revision", "title": f"Revisión de accesos {t}: {faltan} sin confirmar",
                      "why": "Confirma quién sigue necesitando cada perfil", "urgency": 2 if ultimo_mes else 1,
                      "link": "#/plataforma/accesos", "when": None, "detail": None})
    if usuario.acceso.completo and usuario.puede("administrador"):
        for (perfil, oid), d in decisiones.items():
            if d.decision == "quitar" and any(m["oid"] == oid for m in miembros.get(perfil, [])):
                items.append({"type": "revision", "title": f"Quitar a {d.member_name} de {perfil.replace(':', ' ')}",
                              "why": f"Lo decidió {d.decided_by} en la revisión {t}: quítalo del grupo en Terraform",
                              "urgency": 2, "link": "#/plataforma/accesos", "when": d.decided_at.isoformat() if d.decided_at else None,
                              "detail": d.note})
    return items
