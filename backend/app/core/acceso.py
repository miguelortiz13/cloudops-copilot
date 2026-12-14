"""
Acceso por área y alcance por equipo (fase 8.1, docs/plan/13).

Dos ejes: el **perfil** (grupos de Entra ID de área) dice qué dominios ve una persona y con qué nivel; el
**alcance** (grupos de equipo) limita los datos a lo de su equipo.

Cerrado por defecto: cada ruta del API está clasificada en `REGLAS`, y una que no lo esté se rechaza (una prueba
falla si aparece una sin clasificar). Quien solo tiene equipo llega únicamente a `RUTAS_DE_EQUIPO`, cuyos
manejadores filtran con `Alcance`; el resto responde 403.

Se enciende con `AUTHZ_AREAS` o `AUTHZ_TEAMS` (Terraform). Sin ellas, rige solo el rol de siempre. Encendido, estar
asignado a la aplicación (app role de lector) ya no da acceso a datos: hace falta un grupo. Los grupos de
Administradores, Operadores y Lectores ven todo, con su rol, y quedan fuera de estos filtros.
"""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Tuple

VER, GESTIONAR, ADMINISTRAR = 1, 2, 3
ROL = {VER: "lector", GESTIONAR: "operador", ADMINISTRAR: "administrador"}
DOMINIOS = ("inicio", "activos", "costos", "riesgo", "operacion", "plataforma")

# Nivel por dominio y capacidades sueltas (fuera de su dominio) de cada área.
AREAS: Dict[str, Tuple[Dict[str, int], FrozenSet[str]]] = {
    "soporte": ({"inicio": VER, "activos": VER, "riesgo": VER, "operacion": GESTIONAR}, frozenset()),
    "seguridad": ({"inicio": VER, "activos": VER, "riesgo": GESTIONAR, "operacion": VER}, frozenset({"auditoria"})),
    # Aprobar excepciones es de cumplimiento y no de seguridad: separación de funciones.
    "cumplimiento": ({"inicio": VER, "activos": VER, "riesgo": VER}, frozenset({"auditoria", "reportes", "excepciones"})),
    "finops": ({"inicio": VER, "activos": VER, "costos": GESTIONAR}, frozenset({"reportes"})),
    "plataforma": ({"inicio": VER, "activos": GESTIONAR, "costos": VER, "riesgo": VER, "operacion": GESTIONAR,
                    "plataforma": ADMINISTRAR}, frozenset({"auditoria", "reportes"})),
    "direccion": ({"inicio": VER, "costos": VER, "riesgo": VER, "operacion": VER}, frozenset({"reportes"})),
}
# Rol con el que entra cada capacidad a su ruta (lo exige el manejador) y la sección del panel que abre.
CAPACIDAD = {"auditoria": ("administrador", "plataforma/auditoria"), "reportes": ("lector", "plataforma/reportes"),
             "excepciones": ("operador", "riesgo/cumplimiento")}

COMUN, PROPIETARIO = "comun", "propietario"
# (método o None, ruta) → dominio, "comun", "propietario" (solo administradores) o "cap:<capacidad>". Gana la primera.
REGLAS: List[Tuple[Optional[str], str, str]] = [
    (None, r"/api/me", COMUN),
    (None, r"/api/(accounts|chat|sync/status|inventory/(subscriptions|health))", COMUN),
    ("POST", r"/api/riesgo/excepciones(/borrador)?", "cap:excepciones"),
    ("DELETE", r"/api/riesgo/excepciones/\d+", "cap:excepciones"),
    (None, r"/api/admin/audit", "cap:auditoria"),
    (None, r"/api/reports/[^/]+", "cap:reportes"),
    # Emitir un token MCP es dar acceso: solo administradores.
    (None, r"/api/ia/mcp/.+", PROPIETARIO),
    # Pedir un acceso temporal lo puede cualquiera (ver `decidir`); aprobarlo, solo un administrador.
    (None, r"/api/accesos(/revision)?", COMUN),
    (None, r"/api/accesos/\d+/(aprobar|rechazar|revocar)", PROPIETARIO),
    # Decidir sobre una solicitud de infraestructura es del administrador (fase 9.1).
    ("POST", r"/api/activos/golden-paths/\d+/(aprobar|rechazar|cambios|reintentar)", PROPIETARIO),
    (None, r"/api/inicio/.+", "inicio"),
    (None, r"/api/settings/incidents", "operacion"),
    (None, r"/api/settings/k8s/[^/]+", "activos"),
    (None, r"/api/(activos|inventory|iac|k8s)/.+", "activos"),
    (None, r"/(api/(stats|resources|subscriptions|sync|history/kpis))?", "activos"),
    (None, r"/api/(costos|finops)/.+|/api/history/costs|/api/recommendations(/.+)?", "costos"),
    (None, r"/api/(findings|compliance)(/.+)?|/api/(secops|riesgo)/.+", "riesgo"),
    (None, r"/api/(incidents|silences)(/.+)?|/api/(notifications|checks)|/api/operacion/.+", "operacion"),
    (None, r"/api/(admin|ia|integration)/.+|/api/settings(-history)?(/.+)?", "plataforma"),
]
# Lo único que alcanza quien solo tiene equipo. Cada manejador de aquí filtra con `usuario.alcance`.
RUTAS_DE_EQUIPO: List[Tuple[str, str, str]] = [
    ("GET", r"/api/(accounts|inventory/health)", "activos"),
    ("POST", r"/api/chat", COMUN),
    ("GET", r"/api/inicio/pendientes", "inicio"),
    ("POST", r"/api/inicio/pendientes/priorizar", "inicio"),
    ("GET", r"/api/activos/(recursos|ficha|productos|servicios(/[a-z0-9-]+)?)", "activos"),
    ("POST", r"/api/activos/ficha/explicacion", "activos"),
    # Pedir no cambia nada en la nube: abre un PR en el repositorio de su proyecto.
    ("GET", r"/api/activos/golden-paths(/vista|/\d+)?", "activos"),
    ("POST", r"/api/activos/golden-paths(/vista-stack|/\d+/(comentar|reenviar|cancelar|vincular))?", "activos"),
    ("GET", r"/api/findings(/\d+/events)?", "riesgo"),
    ("GET", r"/api/incidents(/\d+|/stats)?", "operacion"),
]
SECCIONES_DE_EQUIPO = ("inicio/resumen", "activos/servicios", "activos/recursos", "activos/pedir", "riesgo/hallazgos", "operacion/incidentes")


@dataclass(frozen=True)
class Alcance:
    """Lo que un equipo puede ver. Todo lo que no coincide queda fuera."""

    projects: FrozenSet[str] = frozenset()  # en minúsculas
    accounts: FrozenSet[str] = frozenset()
    namespaces: FrozenSet[str] = frozenset()  # "cluster/namespace"

    def proyecto(self, valor: Optional[str]) -> bool:
        return bool(valor) and valor.strip().lower() in self.projects

    def namespace(self, cluster: Optional[str], nombre: Optional[str]) -> bool:
        return bool(cluster and nombre) and f"{cluster}/{nombre}" in self.namespaces

    def recurso(self, r: Dict[str, Any]) -> bool:
        """`r`: fila del inventario precalculado (sin `project`, por ser de una recolección anterior, queda fuera)."""
        if r.get("provider") == "kubernetes":
            return self.namespace((r.get("account_uid") or "").split("/", 1)[-1], r.get("group"))
        return self.proyecto(r.get("project")) or r.get("account_uid") in self.accounts

    def incidente(self, i: Any) -> bool:
        """Todas sus alertas tienen que ser de namespaces del equipo: uno mezclado con lo de otro no se ve."""
        alertas = i.alerts or []
        return bool(alertas) and all(self.namespace(i.cluster, (a.get("labels") or {}).get("namespace")) for a in alertas)


@dataclass(frozen=True)
class Acceso:
    """Qué puede ver una persona. `completo`: administradores, operadores y lectores de siempre."""

    completo: bool = False
    dominios: Dict[str, int] = field(default_factory=dict)
    capacidades: FrozenSet[str] = frozenset()
    perfiles: Tuple[str, ...] = ()
    equipos: Tuple[str, ...] = ()
    alcance: Optional[Alcance] = None

    def ve(self, dominio: str) -> bool:
        return self.completo or dominio in self.dominios

    def alcance_en(self, dominio: str) -> Optional[Alcance]:
        """El alcance con el que ve el dominio; None = sin límite (lo cubre su rol o su área)."""
        return None if self.ve(dominio) else (self.alcance or Alcance())

    def a_dict(self) -> Dict[str, Any]:
        """Lo que el panel necesita para mostrar u ocultar: el rol por dominio y, por sección, el que difiere de su dominio."""
        secciones = {s: "lector" for s in SECCIONES_DE_EQUIPO if self.alcance is not None and not self.ve(s.split("/")[0])}
        if "riesgo" in self.dominios:
            secciones["riesgo/cumplimiento"] = "lector"  # sus acciones son las excepciones: otra capacidad
        secciones.update({CAPACIDAD[c][1]: CAPACIDAD[c][0] for c in self.capacidades})
        if self.dominios or secciones:
            secciones["plataforma/accesos"] = "lector"  # pedir más por unas horas (8.4); sin perfil, se pide en su pantalla
        return {"limited": not self.completo, "domains": {d: ROL[n] for d, n in self.dominios.items()},
                "sections": {} if self.completo else secciones, "profiles": list(self.perfiles), "teams": list(self.equipos)}


TODO = Acceso(completo=True)


@dataclass(frozen=True)
class Decision:
    rol: Optional[str]  # None: el rol de siempre
    alcance: Optional[Alcance]


def _json_del_entorno(nombre: str) -> Dict[str, Any]:
    try:
        datos = json.loads(os.getenv(nombre, "") or "{}")
        return {str(k).lower(): v for k, v in datos.items()} if isinstance(datos, dict) else {}
    except ValueError:
        print(f"[acceso] {nombre} no es JSON válido: no da acceso a nadie.")
        return {}


def activo() -> bool:
    """Con una variable mal escrita también está activo: entran solo los grupos de rol."""
    return bool(os.getenv("AUTHZ_AREAS", "").strip() or os.getenv("AUTHZ_TEAMS", "").strip())


def _armar(areas: List[str], equipos: List[Dict[str, Any]]) -> Acceso:
    dominios: Dict[str, int] = {}
    capacidades: FrozenSet[str] = frozenset()
    for a in areas:
        niveles, caps = AREAS[a]
        capacidades |= caps
        for d, n in niveles.items():
            dominios[d] = max(n, dominios.get(d, 0))
    alcance = Alcance(
        projects=frozenset(str(p).strip().lower() for e in equipos for p in e.get("projects") or []),
        accounts=frozenset(str(c) for e in equipos for c in e.get("accounts") or []),
        namespaces=frozenset(str(n) for e in equipos for n in e.get("namespaces") or [])) if equipos else None
    return Acceso(dominios=dominios, capacidades=capacidades, perfiles=tuple(sorted(set(areas))),
                  equipos=tuple(sorted({str(e.get("name")) for e in equipos})), alcance=alcance)


def de_grupos(grupos: List[str], temporales: Iterable[str] = ()) -> Acceso:
    """El acceso de sus grupos más los perfiles temporales aprobados (`area:x`, `equipo:x`, fase 8.4)."""
    areas, equipos = _json_del_entorno("AUTHZ_AREAS"), _json_del_entorno("AUTHZ_TEAMS")
    mios, extra = {str(g).lower() for g in grupos}, set(temporales)
    return _armar([a for g, a in areas.items() if g in mios and a in AREAS] + [a for a in AREAS if f"area:{a}" in extra],
                  [e for g, e in equipos.items() if isinstance(e, dict) and (g in mios or f"equipo:{e.get('name')}" in extra)])


def perfiles_disponibles() -> List[str]:
    return [f"area:{a}" for a in sorted(AREAS)] + sorted(
        f"equipo:{e.get('name')}" for e in _json_del_entorno("AUTHZ_TEAMS").values() if isinstance(e, dict))


def de_perfil(perfil: Optional[str]) -> Acceso:
    """El acceso de un token MCP: vacío = completo (lo emitió un administrador); uno que ya no existe no ve nada."""
    if not perfil:
        return TODO
    tipo, _, nombre = perfil.partition(":")
    if tipo == "area" and nombre in AREAS:
        return _armar([nombre], [])
    if tipo == "equipo":
        return _armar([], [e for e in _json_del_entorno("AUTHZ_TEAMS").values() if isinstance(e, dict) and e.get("name") == nombre])
    return Acceso()


# "Ver como" es de solo lectura: además de GET, los POST que solo consultan y el chat (para comprobar su aislamiento).
_POST_DE_LECTURA = r"/api/(chat|inventory/(summary|resources|history|tag-compliance|manual-creations|export)|iac/terraform-coverage)"


def es_lectura(metodo: str, ruta: str) -> bool:
    return metodo in ("GET", "HEAD") or (metodo == "POST" and bool(re.fullmatch(_POST_DE_LECTURA, ruta)))


def regla(metodo: str, ruta: str) -> Optional[str]:
    return next((destino for m, patron, destino in REGLAS if (m is None or m == metodo) and re.fullmatch(patron, ruta)), None)


def decidir(a: Acceso, metodo: str, ruta: str) -> Optional[Decision]:
    """Cómo entra a la ruta, o None si no puede."""
    if a.completo:
        return Decision(None, None)
    if (ruta == "/api/me" and metodo == "GET") or (ruta in ("/api/accesos", "/api/accesos/revision") and metodo in ("GET", "POST")):
        return Decision("lector", None)
    destino = regla(metodo, ruta)
    if destino is None or destino == PROPIETARIO:
        return None
    if destino.startswith("cap:"):
        cap = destino[4:]
        return Decision(CAPACIDAD[cap][0], None) if cap in a.capacidades else None
    if destino == COMUN and a.dominios:
        return Decision("lector", None)
    if destino in a.dominios:
        return Decision(ROL[a.dominios[destino]], None)
    if a.alcance is not None:
        for m, patron, _ in RUTAS_DE_EQUIPO:
            if m == metodo and re.fullmatch(patron, ruta):
                return Decision("lector", a.alcance)
    return None
