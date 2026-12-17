"""Rutas del dominio Operación para continuidad (`/api/operacion/continuidad`, plan 16)."""

from datetime import date
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.audit import auditar
from app.core.authz import Usuario, requiere
from app.db import engine as db
from app.dominios.activos import catalogo
from app.dominios.operacion import continuidad

router = APIRouter(tags=["operacion"])


def _base():
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Sin base de datos: la continuidad se guarda allí.")


@router.get("/api/operacion/continuidad")
def estado(usuario: Usuario = requiere("lector")):
    """Cada servicio con su BIA (nivel, RTO, RPO, MTPD) y cuánto de su objetivo está demostrado."""
    _base()
    return continuidad.estado()


class Bia(BaseModel):
    tier: str = Field(max_length=4)
    rto: Union[int, str] = Field(description="Minutos, o 30m, 4h, 1d")
    rpo: Union[int, str]
    mtpd: Optional[Union[int, str]] = None
    health_sector: bool = False
    depends_on: List[str] = Field(default_factory=list, max_length=50)
    bia_ref: Optional[str] = Field(default=None, max_length=200)
    drp_ref: Optional[str] = Field(default=None, max_length=300)
    reviewed_at: Optional[date] = None


@router.put("/api/operacion/continuidad/{slug}")
def guardar(slug: str, body: Bia, usuario: Usuario = requiere("operador")):
    _base()
    try:
        continuidad.guardar(slug, body.model_dump(), usuario.actor)
    except catalogo.NoExiste:
        raise HTTPException(status_code=404, detail="No existe ese servicio.")
    except continuidad.Invalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    auditar(usuario, "continuidad.bia", objetivo=slug, detalle=body.model_dump(mode="json", exclude_none=True))
    return next(i for i in continuidad.estado()["items"] if i["slug"] == slug)


@router.delete("/api/operacion/continuidad/{slug}")
def borrar(slug: str, usuario: Usuario = requiere("operador")):
    """Quita el BIA del servicio (el servicio sigue en el catálogo)."""
    _base()
    try:
        continuidad.borrar(slug)
    except catalogo.NoExiste:
        raise HTTPException(status_code=404, detail="Ese servicio no tiene BIA.")
    auditar(usuario, "continuidad.bia.borrar", objetivo=slug)
    return {"deleted": slug}


class Importacion(BaseModel):
    rows: List[Dict[str, Any]] = Field(max_length=500)
    apply: bool = False


@router.post("/api/operacion/continuidad/importar")
def importar(body: Importacion, usuario: Usuario = requiere("operador")):
    """Carga el BIA desde una tabla (CSV en el panel). Sin `apply`, vista previa; con errores, no guarda nada."""
    _base()
    try:
        r = continuidad.importar(body.rows, usuario.actor, body.apply)
    except continuidad.Invalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except catalogo.ServicioInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if r["applied"]:
        auditar(usuario, "continuidad.importar", detalle={"creados": r["create"], "actualizados": r["update"]})
    return r
