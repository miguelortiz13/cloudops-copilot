"""Rutas del dominio Activos (`/api/activos/...`, fase 3 del plan 10)."""

from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app import llm
from app.core.audit import auditar
from app.core.authz import Usuario, requiere
from app.db import engine as db
from app.dominios.activos import catalogo, golden_paths, servicio, solicitudes
from app.llm.limits import exigir_cupo

router = APIRouter(tags=["activos"])


@router.get("/api/activos/recursos")
def recursos(q: str = Query(default="", max_length=200), nube: str = "", cuenta: str = "", tipo: str = "",
             en_terraform: Optional[bool] = None, pagina: int = Query(default=1, ge=1),
             por_pagina: int = Query(default=50, ge=1, le=200), usuario: Usuario = requiere("lector")):
    """Recursos de todas las nubes (desde la caché del inventario), ordenados por gasto."""
    return servicio.recursos(q, nube, cuenta, tipo, en_terraform, pagina, por_pagina, usuario.alcance)


@router.get("/api/activos/ficha")
def ficha(uid: str = Query(max_length=600), usuario: Usuario = requiere("lector")):
    """Ficha única: inventario, gasto, hallazgos, clasificación, incidentes y línea de tiempo del recurso."""
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Sin base de datos: la ficha sale de lo que guarda el recolector.")
    try:
        return servicio.ficha(uid, usuario.alcance)
    except servicio.NoExiste:
        raise HTTPException(status_code=404, detail="Ese recurso no está en el inventario.")
    except db.DatabaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Base no disponible: {exc}")


class Pedido(BaseModel):
    uid: str = Field(max_length=600)


@router.post("/api/activos/ficha/explicacion")
def explicacion(body: Pedido, usuario: Usuario = requiere("lector")):
    """La IA explica el recurso: qué es, cuánto cuesta, sus riesgos y qué haría. Cuenta contra el cupo del usuario."""
    if not llm.disponible():
        raise HTTPException(status_code=503, detail="No hay un modelo de lenguaje configurado.")
    exigir_cupo(usuario.actor)
    try:
        return {"uid": body.uid, "explanation": servicio.explicar(body.uid, usuario.actor, usuario.alcance)}
    except servicio.NoExiste:
        raise HTTPException(status_code=404, detail="Ese recurso no está en el inventario.")
    except llm.LLMError as exc:
        raise HTTPException(status_code=502, detail=f"El modelo no respondió: {str(exc)[:200]}")


@router.get("/api/activos/kubernetes/{nombre}/historial")
def historial_kubernetes(nombre: str, dias: int = Query(default=30, ge=1, le=365)):
    """Incidencias del clúster con su inicio, fin y duración (las lleva k8s-watch cada 10 minutos)."""
    from app.collectors import k8s_watch
    from app.services import k8s_fleet

    if nombre not in k8s_fleet.configurados():
        raise HTTPException(status_code=404, detail=f"El clúster {nombre!r} no está configurado.")
    return k8s_watch.historial(nombre, dias)


@router.get("/api/activos/drift")
def drift_terraform():
    """Recursos borrados fuera de Terraform y tags cambiadas a mano (Azure), de la última recolección."""
    from app.dominios.activos import drift
    return drift.leer()


# ---------------------------------------------------------------- catálogo de servicios (fase 8.2, plan 13)

class DatosServicio(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    owner: Optional[str] = Field(default=None, max_length=200)
    repo_url: Optional[str] = Field(default=None, max_length=300)
    runbook_url: Optional[str] = Field(default=None, max_length=300)
    check_url: Optional[str] = Field(default=None, max_length=300)
    project: Optional[str] = Field(default=None, max_length=120)
    product: Optional[str] = Field(default=None, max_length=120)
    cluster: Optional[str] = Field(default=None, max_length=100)
    namespace: Optional[str] = Field(default=None, max_length=100)


def _con_base():
    if not db.is_configured():
        raise HTTPException(status_code=503, detail="Sin base de datos: el catálogo se guarda allí.")


@router.get("/api/activos/servicios")
def servicios(usuario: Usuario = requiere("lector")):
    """Los servicios del catálogo con su puntaje, y los proyectos y namespaces que todavía no tienen servicio."""
    _con_base()
    return catalogo.listar(usuario.alcance)


@router.get("/api/activos/productos")
def productos(usuario: Usuario = requiere("lector")):
    """Producto → servicios del catálogo y microservicios descubiertos por sus etiquetas, con su dueño (plan 15, A5)."""
    _con_base()
    return catalogo.productos(usuario.alcance)


@router.get("/api/activos/servicios/{slug}")
def servicio_detalle(slug: str, usuario: Usuario = requiere("lector")):
    """Ficha del servicio: puntaje por control, recursos, gasto, hallazgos, incidentes y SLO."""
    _con_base()
    try:
        return catalogo.detalle(slug, usuario.alcance)
    except catalogo.NoExiste:
        raise HTTPException(status_code=404, detail="No existe ese servicio.")


@router.post("/api/activos/servicios", status_code=201)
def crear_servicio(body: DatosServicio, usuario: Usuario = requiere("operador")):
    _con_base()
    try:
        slug = catalogo.guardar(body.model_dump(), usuario.actor)
    except catalogo.ServicioInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    auditar(usuario, "servicio.crear", objetivo=slug)
    return catalogo.detalle(slug)


@router.put("/api/activos/servicios/{slug}")
def cambiar_servicio(slug: str, body: DatosServicio, usuario: Usuario = requiere("operador")):
    _con_base()
    try:
        catalogo.guardar(body.model_dump(), usuario.actor, slug)
    except catalogo.NoExiste:
        raise HTTPException(status_code=404, detail="No existe ese servicio.")
    except catalogo.ServicioInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    auditar(usuario, "servicio.cambiar", objetivo=slug, detalle=body.model_dump(exclude_none=True))
    return catalogo.detalle(slug)


@router.delete("/api/activos/servicios/{slug}")
def borrar_servicio(slug: str, usuario: Usuario = requiere("operador")):
    """Quita el servicio del catálogo (no toca ningún recurso)."""
    _con_base()
    try:
        catalogo.borrar(slug)
    except catalogo.NoExiste:
        raise HTTPException(status_code=404, detail="No existe ese servicio.")
    auditar(usuario, "servicio.borrar", objetivo=slug)
    return {"deleted": slug}


class Pedido(BaseModel):
    kind: str = Field(default="complemento", pattern="^(complemento|especial|stack|cambio|baja)$")
    path: Optional[str] = Field(default=None, max_length=40)
    project: str = Field(max_length=120)
    name: str = Field(max_length=30)
    size_gb: Optional[int] = None
    tier: str = Field(default="S", pattern="^[SML]$")
    connection: Optional[str] = Field(default=None, max_length=80)
    reason: str = Field(min_length=5, max_length=500)
    cost_usd: Optional[float] = None
    manifest: Optional[Dict[str, Any]] = None  # stack y cambio (fase 9.3); lo valida stacks.validar
    parent_id: Optional[int] = None  # cambio y baja: el stack sobre el que van


class VistaStack(BaseModel):
    path: str = Field(max_length=40)
    project: str = Field(max_length=120)
    name: str = Field(max_length=30)
    manifest: Dict[str, Any]
    parent_id: Optional[int] = None


class Vinculo(BaseModel):
    pr_number: int
    file: str = Field(max_length=200)


def _exigir_proyecto(usuario: Usuario, proyecto: str) -> None:
    if not golden_paths.puede_pedir(usuario, proyecto):
        raise HTTPException(status_code=403, detail="Solo el equipo del proyecto o quien gestiona activos puede pedir infraestructura para él.")


@router.get("/api/activos/golden-paths")
def ver_golden_paths(usuario: Usuario = requiere("lector")):
    """Qué puede pedir quien consulta, y las solicitudes de su alcance con el estado de su PR."""
    _con_base()
    golden_paths.actualizar()
    return {**golden_paths.opciones(usuario), "items": golden_paths.listar(usuario.alcance)}


@router.get("/api/activos/golden-paths/vista")
def vista_golden_path(path: str, project: str, name: str, size_gb: Optional[int] = None, tier: str = "S",
                      connection: Optional[str] = None, usuario: Usuario = requiere("lector")):
    """Lo que se crearía: recursos, costo, guardrails, cupo, quién lo aprueba, cómo usarlo y el Terraform. No escribe nada."""
    _exigir_proyecto(usuario, project)
    try:
        return solicitudes.previsualizar(usuario, path, project, name, size_gb, tier, connection)
    except golden_paths.PedidoInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class Comentario(BaseModel):
    comment: Optional[str] = Field(default=None, max_length=2000)
    until: Optional[date] = None  # al aprobar una especial: hasta cuándo vale la excepción (fase 9.6)


class Reenvio(Comentario):
    name: Optional[str] = Field(default=None, max_length=30)
    size_gb: Optional[int] = None
    reason: Optional[str] = Field(default=None, min_length=5, max_length=500)
    cost_usd: Optional[float] = None
    manifest: Optional[Dict[str, Any]] = None


def _flujo(accion):
    """Traduce los errores del flujo a respuestas HTTP."""
    try:
        return accion()
    except solicitudes.NoExiste:
        raise HTTPException(status_code=404, detail="No existe esa solicitud.")
    except solicitudes.NoPermitido as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except golden_paths.PedidoInvalido as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/activos/golden-paths", status_code=201)
def pedir_golden_path(body: Pedido, usuario: Usuario = requiere("lector")):
    """
    Registra la solicitud (fase 9.1): un complemento del catálogo (`path`) o una especial (`kind: especial`, con su costo).
    Queda en revisión del administrador, salvo lo que la política aprueba sola; al aprobarse un complemento se abre el PR.
    """
    _con_base()
    _exigir_proyecto(usuario, body.project)
    repo = (golden_paths.proyectos().get(body.project) or {}).get("repo", "")
    if body.kind in ("complemento", "stack", "cambio", "baja") and not golden_paths.cliente(repo).configurado():
        raise HTTPException(status_code=503, detail="La GitHub App no está configurada.")
    return _flujo(lambda: solicitudes.crear(usuario, body.kind, body.project, body.name, body.reason.strip(), body.path, body.size_gb,
                                            body.cost_usd, body.tier, body.connection, body.manifest, body.parent_id))


@router.post("/api/activos/golden-paths/vista-stack")
def vista_stack(body: VistaStack, usuario: Usuario = requiere("lector")):
    """
    Lo que se crearía con un stack nuevo o un cambio (fase 9.3): recursos, costo (y su delta en un cambio), *diff* del
    manifiesto, guardrails, quién lo aprueba y el Terraform. No escribe nada. Es POST porque el manifiesto es un objeto.
    """
    _exigir_proyecto(usuario, body.project)
    return _flujo(lambda: solicitudes.previsualizar_stack(usuario, body.path, body.project, body.name, body.manifest, body.parent_id))


@router.get("/api/activos/golden-paths/{id_}")
def ver_solicitud(id_: int, usuario: Usuario = requiere("lector")):
    _con_base()
    return _flujo(lambda: solicitudes.detalle(id_, usuario))


@router.post("/api/activos/golden-paths/{id_}/comentar")
def comentar_solicitud(id_: int, body: Comentario, usuario: Usuario = requiere("lector")):
    if not (body.comment or "").strip():
        raise HTTPException(status_code=400, detail="El comentario está vacío.")
    return _flujo(lambda: solicitudes.comentar(id_, usuario, body.comment.strip()) and solicitudes.detalle(id_, usuario))


@router.post("/api/activos/golden-paths/{id_}/reenviar")
def reenviar_solicitud(id_: int, body: Reenvio, usuario: Usuario = requiere("lector")):
    return _flujo(lambda: solicitudes.reenviar(id_, usuario, body.comment, body.name, body.size_gb, body.reason, body.cost_usd,
                                               body.manifest) and solicitudes.detalle(id_, usuario))


@router.post("/api/activos/golden-paths/{id_}/vincular")
def vincular_pr(id_: int, body: Vinculo, usuario: Usuario = requiere("lector")):
    """Fase 9.6: el PR (y el archivo) con el Terraform de una especial aprobada; el check lo marca fuera de catálogo hasta su vencimiento."""
    return _flujo(lambda: solicitudes.vincular(id_, usuario, body.pr_number, body.file.strip()))


@router.post("/api/activos/golden-paths/{id_}/cancelar")
def cancelar_solicitud(id_: int, body: Comentario, usuario: Usuario = requiere("lector")):
    return _flujo(lambda: solicitudes.cancelar(id_, usuario, body.comment) and solicitudes.detalle(id_, usuario))


@router.post("/api/activos/golden-paths/{id_}/{accion}")
def decidir_solicitud(id_: int, accion: str, body: Comentario, usuario: Usuario = requiere("administrador")):
    """aprobar, rechazar, cambios (pedir cambios) o reintentar abrir el PR."""
    if accion not in ("aprobar", "rechazar", "cambios", "reintentar"):
        raise HTTPException(status_code=404, detail="No existe esa acción.")
    return _flujo(lambda: solicitudes.decidir(id_, usuario, accion, body.comment, body.until) and solicitudes.detalle(id_, usuario))
