"""Rutas del dominio Operación para continuidad (`/api/operacion/continuidad`, plan 16)."""

from datetime import date
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.audit import auditar
from app.core import deps
from app.core.authz import Usuario, requiere
from app.db import engine as db
from app.dominios.activos import catalogo
from app.dominios.operacion import continuidad, evidencia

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


# ---------------------------------------------------------------- bóveda de evidencia y bitácora (10.3)

def _credenciales(svc) -> object:
    return getattr(getattr(svc, "azure", None), "azure_credentials", None)


def _o_error(fn):
    try:
        return fn()
    except evidencia.Invalida as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except evidencia.NoDisponible as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except LookupError:
        raise HTTPException(status_code=404, detail="No existe esa evidencia.")


@router.get("/api/operacion/evidencia/estado")
def evidencia_estado(svc=Depends(deps.services), usuario: Usuario = requiere("lector")):
    """Si la bóveda es inmutable (y sus contenedores tienen política), cuántas piezas guarda y cuántas fallaron al verificar."""
    _base()
    return evidencia.estado(_credenciales(svc))


@router.get("/api/operacion/evidencia")
def evidencia_listar(servicio: Optional[str] = Query(default=None, max_length=120), usuario: Usuario = requiere("lector")):
    _base()
    return {"items": evidencia.listar(servicio)}


@router.post("/api/operacion/evidencia", status_code=201)
async def evidencia_subir(request: Request, tipo: str = Query(max_length=20), nombre: str = Query(min_length=1, max_length=200),
                          servicio: Optional[str] = Query(default=None, max_length=120),
                          descripcion: Optional[str] = Query(default=None, max_length=500),
                          svc=Depends(deps.services), usuario: Usuario = requiere("operador")):
    """El archivo va en el cuerpo (binario, hasta 25 MB); sus datos, en la consulta. Queda inmutable: no se puede borrar."""
    _base()
    largo = request.headers.get("content-length")
    if largo and largo.isdigit() and int(largo) > evidencia.MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera 25 MB.")
    datos = bytearray()
    async for parte in request.stream():
        datos += parte
        if len(datos) > evidencia.MAX_BYTES:
            raise HTTPException(status_code=413, detail="El archivo supera 25 MB.")
    r = _o_error(lambda: evidencia.subir(bytes(datos), nombre, request.headers.get("content-type", ""), servicio, tipo,
                                                  descripcion, usuario.actor, _credenciales(svc)))
    auditar(usuario, "evidencia.subir", objetivo=f"evidencia/{r['id']}", detalle={"servicio": servicio, "sha256": r["sha256"], "tipo": tipo})
    return r


@router.get("/api/operacion/evidencia/{evidencia_id}/archivo")
def evidencia_archivo(evidencia_id: int, svc=Depends(deps.services), usuario: Usuario = requiere("lector")):
    _base()
    datos, nombre, tipo = _o_error(lambda: evidencia.descargar(evidencia_id, _credenciales(svc)))
    auditar(usuario, "evidencia.descargar", objetivo=f"evidencia/{evidencia_id}")
    seguro = evidencia._nombre_seguro(nombre)
    return Response(content=datos, media_type="application/octet-stream",  # nunca se sirve como HTML ni se interpreta
                    headers={"Content-Disposition": f'attachment; filename="{seguro}"', "X-Content-Type-Options": "nosniff",
                             "X-Original-Content-Type": tipo})


@router.post("/api/operacion/evidencia/{evidencia_id}/verificar")
def evidencia_verificar(evidencia_id: int, svc=Depends(deps.services), usuario: Usuario = requiere("operador")):
    _base()
    r = _o_error(lambda: evidencia.verificar(evidencia_id, usuario.actor, _credenciales(svc)))
    auditar(usuario, "evidencia.verificar", objetivo=f"evidencia/{evidencia_id}", resultado="ok" if r["verified_ok"] else "error")
    return r


@router.get("/api/operacion/bitacora")
def bitacora(servicio: Optional[str] = Query(default=None, max_length=120), usuario: Usuario = requiere("lector")):
    _base()
    return {"items": evidencia.bitacora(servicio)}


class Entrada(BaseModel):
    service: Optional[str] = Field(default=None, max_length=120)
    kind: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=4000)


@router.post("/api/operacion/bitacora", status_code=201)
def anotar(body: Entrada, usuario: Usuario = requiere("operador")):
    """Agrega una entrada (nota, decisión o comunicación). La bitácora no se edita ni se borra."""
    _base()
    r = _o_error(lambda: evidencia.anotar(body.service, body.kind, body.text, usuario.actor))
    auditar(usuario, "continuidad.bitacora", objetivo=body.service, detalle={"tipo": body.kind})
    return r
