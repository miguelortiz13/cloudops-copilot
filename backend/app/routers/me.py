"""Quien soy y que puedo hacer: el panel muestra u oculta acciones con esto."""

from fastapi import APIRouter, Request

from app.core.audit import auditar
from app.core.authz import usuario_actual

router = APIRouter(tags=["session"])


@router.get("/api/me")
def me(request: Request):
    usuario = usuario_actual(request)
    # El panel pide /api/me al cargar: cada visita "como otro perfil" queda en la auditoría.
    if usuario.viendo_como:
        auditar(usuario, "acceso.ver_como", usuario.viendo_como)
    return usuario.a_dict()
