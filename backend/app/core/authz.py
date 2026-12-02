"""
Autorizacion por rol (app roles de Entra ID).

La autenticacion (services/auth.py) dice quien es; esto dice que puede hacer.
Los roles son jerarquicos:

| Rol           | App role del API   | Puede                                                  |
|---------------|--------------------|--------------------------------------------------------|
| lector        | CloudOps.Reader    | todo lo que lee                                        |
| operador      | CloudOps.Operator  | + gestionar hallazgos, sincronizar, agente Kubernetes, |
|               |                    |   alertas de prueba a Teams                            |
| administrador | CloudOps.Admin     | + estado de la base, auditoria, reiniciar clientes     |

El rol sale de los grupos de seguridad de Entra ID (claim `groups`, grupos
configurados en AUTHZ_GROUP_*) y de los app roles del token (claim `roles`):
gana el mayor. Un usuario sin grupo ni app role es lector: tener acceso nunca
implica poder escribir. Con AUTH_ENABLED=false (desarrollo local)
todo el mundo es administrador; el arranque ya advierte de ese modo.
"""

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fastapi import Depends, HTTPException, Request

from app.core import acceso as modelo
from app.services import auth

NIVELES = {"lector": 1, "operador": 2, "administrador": 3}
ROL_DE_APP_ROLE = {
    "CloudOps.Reader": "lector",
    "CloudOps.Operator": "operador",
    "CloudOps.Admin": "administrador",
}


def grupos_por_rol() -> Dict[str, str]:
    """object id del grupo de Entra ID => rol (variables AUTHZ_GROUP_*)."""
    pares = {
        os.getenv("AUTHZ_GROUP_ADMIN", ""): "administrador",
        os.getenv("AUTHZ_GROUP_OPERATOR", ""): "operador",
        os.getenv("AUTHZ_GROUP_READER", ""): "lector",
    }
    return {g.strip().lower(): r for g, r in pares.items() if g.strip()}


@dataclass
class Usuario:
    nombre: str
    upn: str
    oid: str
    rol: str
    app_roles: List[str] = field(default_factory=list)
    # De donde sale el rol: "grupo", "app_role", "por_defecto" o "sin_autenticacion".
    origen: str = "por_defecto"
    # Fase 8.1: qué puede ver, y el alcance con el que entró a esta ruta (None = sin límite).
    acceso: modelo.Acceso = modelo.TODO
    alcance: Optional[modelo.Alcance] = None
    # Perfil que un administrador está previsualizando ("Ver como"), o None.
    viendo_como: Optional[str] = None

    @property
    def actor(self) -> str:
        """Como aparece en historiales y auditoria."""
        return self.upn or self.nombre or self.oid or "desconocido"

    def puede(self, rol: str) -> bool:
        return NIVELES[self.rol] >= NIVELES[rol]

    def a_dict(self) -> Dict:
        return {
            "name": self.nombre, "upn": self.upn, "role": self.rol, "app_roles": self.app_roles, "role_source": self.origen,
            "permissions": {r: self.puede(r) for r in NIVELES},
            "auth_enabled": auth.AUTH_ENABLED, "access": self.acceso.a_dict(),
            "viewing_as": self.viendo_como,
            "view_as_options": modelo.perfiles_disponibles() if modelo.activo() and self.acceso.completo and self.puede("administrador") else [],
        }


CABECERA_VER_COMO = "X-Ver-Como"


def _rol_completo(datos: Dict) -> Tuple[str, str]:
    """(rol, origen) que dan los grupos de rol y los app roles, sin perfiles."""
    mapa = grupos_por_rol()
    candidatos = [(mapa[g.lower()], "grupo") for g in datos.get("groups") or [] if g.lower() in mapa]
    candidatos += [(ROL_DE_APP_ROLE[r], "app_role") for r in datos.get("roles") or [] if r in ROL_DE_APP_ROLE]
    return max(candidatos, key=lambda c: NIVELES[c[0]]) if candidatos else ("lector", "por_defecto")


def _ver_como(request: Request, perfil: str) -> Optional[str]:
    """Cambia el acceso por el de `perfil`; solo un administrador y solo para leer. Devuelve el motivo del rechazo."""
    if not (modelo.activo() and request.state.acceso.completo and _rol_completo(request.state.user)[0] == "administrador"):
        return "Solo un administrador puede ver como otro perfil."
    if perfil not in modelo.perfiles_disponibles():
        return "Ese perfil no existe."
    if not modelo.es_lectura(request.method, request.scope["path"]):
        return f"Estás viendo como {perfil.replace(':', ' ')}: es solo lectura."
    request.state.acceso, request.state.ver_como = modelo.de_perfil(perfil), perfil
    return None


def _acceso_de(datos: Dict) -> modelo.Acceso:
    """Completo para los grupos de rol (y los app roles por encima de lector); para el resto, su perfil y su equipo."""
    if not modelo.activo():
        return modelo.TODO
    mapa, grupos = grupos_por_rol(), [str(g).lower() for g in datos.get("groups") or []]
    if any(g in mapa for g in grupos) or {"CloudOps.Operator", "CloudOps.Admin"} & set(datos.get("roles") or []):
        return modelo.TODO
    from app.dominios.plataforma.accesos import vigentes  # aquí: ese módulo importa este

    return modelo.de_grupos(grupos, vigentes(datos.get("oid")))


def autorizar(request: Request) -> Optional[str]:
    """Deja en la petición con qué rol y alcance entra a la ruta, o devuelve el motivo del rechazo."""
    request.state.acceso = _acceso_de(request.state.user)
    perfil = request.headers.get(CABECERA_VER_COMO)
    if perfil:
        motivo = _ver_como(request, perfil)
        if motivo:
            return motivo
    a = request.state.acceso
    d = modelo.decidir(a, request.method, request.scope["path"])
    request.state.decision = d
    if d is not None:
        return None
    print(f"[acceso] Denegado: {request.state.user.get('upn')} ({', '.join(a.perfiles + a.equipos) or 'sin perfil'}) -> "
          f"{request.method} {request.scope['path']}")
    return ("Tu perfil no incluye esta sección." if a.perfiles or a.equipos
            else "Tu cuenta no tiene un perfil asignado: pide acceso a quien administra la plataforma.")


def usuario_actual(request: Request) -> Usuario:
    if not auth.AUTH_ENABLED:
        return Usuario(nombre="Desarrollo local", upn="", oid="", rol="administrador", origen="sin_autenticacion")
    datos = getattr(request.state, "user", None) or {}
    a, d = getattr(request.state, "acceso", modelo.TODO), getattr(request.state, "decision", None)
    if not a.completo:
        # Sin decisión (no pasó por el control) no hay rol que suponer.
        if d is None:
            raise HTTPException(status_code=403, detail="Tu perfil no incluye esta sección.")
        return Usuario(nombre=datos.get("name") or "", upn=datos.get("upn") or "", oid=datos.get("oid") or "", rol=d.rol,
                       app_roles=list(datos.get("roles") or []), origen="perfil", acceso=a, alcance=d.alcance,
                       viendo_como=getattr(request.state, "ver_como", None))
    app_roles = list(datos.get("roles") or [])
    rol, origen = _rol_completo(datos)
    return Usuario(nombre=datos.get("name") or "", upn=datos.get("upn") or "", oid=datos.get("oid") or "",
                   rol=rol, app_roles=app_roles, origen=origen)


def requiere(rol: str):
    """Dependencia que exige al menos `rol`: `dependencies=[requiere("operador")]`."""
    if rol not in NIVELES:
        raise ValueError(rol)

    def verificar(request: Request) -> Usuario:
        usuario = usuario_actual(request)
        if not usuario.puede(rol):
            print(f"[authz] Denegado: {usuario.actor} ({usuario.rol}) -> {request.method} {request.url.path} requiere {rol}")
            raise HTTPException(status_code=403, detail=f"Esta acción requiere el rol {rol}; tu rol es {usuario.rol}.")
        return usuario

    return Depends(verificar)
