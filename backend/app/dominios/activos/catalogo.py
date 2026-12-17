"""
Catálogo de servicios y scorecards (fase 8.2, plan 13).

Un servicio reconoce lo suyo por la tag `Project` de los recursos, por su clúster y namespace, y por la URL de su
chequeo HTTP. De ahí salen su gasto, hallazgos, incidentes y SLO, y un puntaje de madurez: los controles que
cumple sobre los que le aplican (lo que no aplica o no tiene dato no suma ni resta).
"""

import os
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select

from app.ai.incidentes import ABIERTOS
from app.collectors import slo
from app.core import ajustes
from app.db import engine as db
from app.db.models import CollectorRun, CostDaily, Finding, Incident, Resource, Service, ServiceContinuity
from app.providers.kubernetes.provider import SISTEMA_POR_DEFECTO

DIAS = 30
ACTIVOS = ("abierto", "asumido")
IAC_MINIMO = 90
# Scorecards de Kubernetes (agente 1.5.0): control -> (regla, nombre, arreglo). Solo aparecen si el servicio tiene cargas.
CONTROLES_K8S = (
    ("probes", "k8s.workload.no-probes", "Probes de readiness y liveness", "Agrega readinessProbe y livenessProbe a sus contenedores."),
    ("secretos", "k8s.workload.plaintext-secret-env", "Sin credenciales en claro", "Pasa esas variables a un Secret con secretKeyRef."),
    ("pdb", "k8s.workload.no-pdb", "PodDisruptionBudget si tiene réplicas", "Crea un PodDisruptionBudget que elija sus pods."),
    ("hpa", "k8s.workload.no-autoscaling", "Autoescalado", "Crea un HorizontalPodAutoscaler para sus Deployments."),
    ("imagen", "k8s.workload.mutable-image-tag", "Imagen con versión fija", "Usa una etiqueta de versión o el digest, nunca latest."),
)
CAMPOS = ("name", "description", "owner", "repo_url", "runbook_url", "check_url", "project", "product", "cluster", "namespace")


class NoExiste(LookupError):
    pass


class ServicioInvalido(ValueError):
    pass


def _slug(nombre: str) -> str:
    plano = unicodedata.normalize("NFKD", nombre.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plano).strip("-")[:60]


def _tag(tags: Optional[Dict[str, Any]], clave: str) -> Optional[str]:
    return next((str(v) for k, v in (tags or {}).items() if k.lower() == clave), None)


def _limpios(datos: Dict[str, Any]) -> Dict[str, Optional[str]]:
    d = {k: (str(datos.get(k) or "").strip() or None) for k in CAMPOS}
    if not d["name"] or not _slug(d["name"]):
        raise ServicioInvalido("El servicio necesita un nombre con letras o números.")
    for k in ("repo_url", "runbook_url", "check_url"):
        if d[k] and not re.match(r"^https://[A-Za-z0-9.-]+(:\d+)?(/\S*)?$", d[k]):
            raise ServicioInvalido(f"{k} debe ser una URL https.")
    if bool(d["cluster"]) != bool(d["namespace"]):
        raise ServicioInvalido("El clúster y el namespace van juntos.")
    if not (d["project"] or d["cluster"] or d["check_url"] or d["product"]):
        raise ServicioInvalido("Indica cómo se reconoce: la tag Project, el clúster y namespace, la URL de su chequeo o su producto "
                               "(con el producto, sus componentes son los que llevan su nombre en la tag Service).")
    return d


def guardar(datos: Dict[str, Any], actor: str, slug: Optional[str] = None) -> str:
    """Crea (sin `slug`) o cambia un servicio. Devuelve su slug, que no cambia al renombrarlo."""
    try:
        return _guardar(datos, actor, slug)
    finally:
        _listados.clear()  # después de confirmar: el listado de antes ya no vale


def _guardar(datos: Dict[str, Any], actor: str, slug: Optional[str] = None) -> str:
    d, ahora = _limpios(datos), datetime.now(timezone.utc)
    with db.session_scope() as s:
        if slug is None:
            nuevo = _slug(d["name"])
            if s.scalar(select(Service.id).where(Service.slug == nuevo)):
                raise ServicioInvalido(f"Ya existe un servicio {nuevo!r}.")
            s.add(Service(slug=nuevo, updated_by=actor, updated_at=ahora, **d))
            return nuevo
        fila = s.scalar(select(Service).where(Service.slug == slug))
        if fila is None:
            raise NoExiste(slug)
        for k, v in d.items():
            setattr(fila, k, v)
        fila.updated_by, fila.updated_at = actor, ahora
        return slug


def borrar(slug: str) -> None:
    try:
        _borrar(slug)
    finally:
        _listados.clear()


def _borrar(slug: str) -> None:
    with db.session_scope() as s:
        fila = s.scalar(select(Service).where(Service.slug == slug))
        if fila is None:
            raise NoExiste(slug)
        # Su BIA se va con él; la FK tiene ON DELETE CASCADE, pero SQLite no la aplica sin PRAGMA.
        continuidad = s.get(ServiceContinuity, fila.id)
        if continuidad is not None:
            s.delete(continuidad)
        s.delete(fila)


# Lo que comparten todos los servicios cambia con la recolección, no con cada visita (plan 15, D1).
# shortcut: caché por proceso de 60 s; con varias réplicas cada una tiene la suya (A1 la pasa a la base).
CACHE_S = 60
_cache: Optional[Tuple[float, Dict[str, Any]]] = None
_lock = threading.Lock()


_listados: Dict[Any, Tuple[float, Dict[str, Any]]] = {}
_lock_listados = threading.Lock()


def _olvidar() -> None:
    global _cache
    with _lock:
        _cache = None
        _listados.clear()


def _datos(s) -> Dict[str, Any]:
    """`_cargar` compartido entre visitas: una sola carga a la vez, las demás esperan y la reusan."""
    global _cache
    with _lock:
        if _cache is None or time.monotonic() - _cache[0] > CACHE_S:
            _cache = (time.monotonic(), _cargar(s))
        return _cache[1]


def _cargar(s) -> Dict[str, Any]:
    """Lo que necesitan todos los servicios, leído una vez e indexado por proyecto y por namespace."""
    hasta = s.scalar(select(func.max(CostDaily.charge_date)))
    gasto: Dict[str, float] = {}
    if hasta:
        gasto = {uid: float(c or 0) for uid, c in s.execute(
            select(CostDaily.resource_uid, func.sum(CostDaily.billed_cost)).where(
                CostDaily.charge_date > hasta - timedelta(days=DIAS), CostDaily.resource_uid.is_not(None))
            .group_by(CostDaily.resource_uid))}
    hallazgos: Dict[str, Counter] = {}
    reglas: Dict[str, set] = defaultdict(set)
    for uid, severidad, regla in s.execute(select(Finding.resource_uid, Finding.severity, Finding.rule_id).where(Finding.status.in_(ACTIVOS))):
        hallazgos.setdefault(uid, Counter())[severidad] += 1
        reglas[uid].add(regla)
    # shortcut: la evidencia es de toda la flota (la última corrida), no por clúster; basta mientras haya pocos clústeres.
    corrida = s.scalars(select(CollectorRun).where(CollectorRun.collector == "findings_kubernetes", CollectorRun.status != "en_curso")
                        .order_by(CollectorRun.started_at.desc()).limit(1)).first()
    recursos = list(s.scalars(select(Resource).where(Resource.deleted_at.is_(None))))
    por_proyecto: Dict[str, List[Resource]] = defaultdict(list)
    por_espacio: Dict[Tuple[str, Optional[str]], List[Resource]] = defaultdict(list)
    por_servicio: Dict[str, List[Resource]] = defaultdict(list)  # tag Service (o app.kubernetes.io/name), plan 15 A5
    for r in recursos:
        servicio = _tag(r.tags, "service")
        if servicio:
            por_servicio[servicio.lower()].append(r)
        proyecto = _tag(r.tags, "project")
        if proyecto:
            por_proyecto[proyecto.lower()].append(r)
        if r.provider == "kubernetes":
            por_espacio[(r.account_uid, r.group_name)].append(r)
    return {
        "recursos": recursos, "por_proyecto": dict(por_proyecto), "por_espacio": dict(por_espacio), "por_servicio": dict(por_servicio),
        "gasto": gasto, "hallazgos": hallazgos, "reglas": dict(reglas),
        "sin_evidencia_k8s": set((corrida.detail or {}).get("rules_without_evidence") or []) if corrida else set(),
        "reglas_desactivadas": set(ajustes.seccion("riesgo")["reglas_desactivadas"]),
        "incidentes": list(s.scalars(select(Incident).where(
            Incident.opened_at >= datetime.now(timezone.utc) - timedelta(days=DIAS)).order_by(Incident.opened_at.desc()))),
        "slos": {x["url"]: x for x in slo.estado()["items"]},
        "obligatorias": ajustes.seccion("gobierno")["tags_obligatorias"],
    }


def _producto(r: Resource) -> str:
    """El producto de un recurso: tag Product (o app.kubernetes.io/part-of) y, si no, la tag Project."""
    return (_tag(r.tags, "product") or _tag(r.tags, "project") or "").lower()


def _suyos(f: Service, datos: Dict[str, Any]) -> List[Resource]:
    """
    Los recursos con su tag Project, en su namespace del clúster o con su nombre en la tag Service (si tiene producto, solo
    los de ese producto: `api` hay en muchos), desde los índices sin recorrer todo el inventario.
    """
    suyos: Dict[str, Resource] = {}
    if f.project:
        suyos.update((r.uid, r) for r in datos["por_proyecto"].get(f.project.lower(), []))
    if f.cluster:
        suyos.update((r.uid, r) for r in datos["por_espacio"].get((f"kubernetes:cluster/{f.cluster}", f.namespace), []))
    producto = (f.product or "").lower()
    for nombre in {f.slug, f.name.lower()}:  # microservicios con su nombre en la tag Service, en uno o varios namespaces
        suyos.update((r.uid, r) for r in datos["por_servicio"].get(nombre, []) if not producto or _producto(r) in (producto, ""))
    return list(suyos.values())


def _es_su_incidente(f: Service, i: Incident) -> bool:
    etiquetas = [a.get("labels") or {} for a in i.alerts or []]
    return bool((f.cluster and i.cluster == f.cluster and any(e.get("namespace") == f.namespace for e in etiquetas))
                or (f.check_url and any(e.get("instance") == f.check_url for e in etiquetas)))


def _control(id_: str, nombre: str, ok: Optional[bool], detalle: str, arreglo: str) -> Dict[str, Any]:
    return {"id": id_, "label": nombre, "ok": ok, "detail": detalle, "fix": arreglo if ok is False else None}


def _visible(f: Service, alcance) -> bool:
    """Un equipo ve el servicio si todo lo que lo identifica en la nube es suyo."""
    vias = ([alcance.proyecto(f.project)] if f.project else []) + ([alcance.namespace(f.cluster, f.namespace)] if f.cluster else [])
    return bool(vias) and all(vias)


def _evaluar(f: Service, datos: Dict[str, Any], alcance=None) -> Dict[str, Any]:
    # El servicio puede reunir algo fuera del alcance (una tag Project en un namespace ajeno): no se muestra ni cuenta.
    recursos = [r for r in _suyos(f, datos) if (alcance is None or alcance.recurso(
        {"provider": r.provider, "account_uid": r.account_uid, "group": r.group_name, "project": _tag(r.tags, "project")}))]
    nube = [r for r in recursos if r.provider != "kubernetes"]
    sev: Counter = Counter()
    for r in recursos:
        sev.update(datos["hallazgos"].get(r.uid, {}))
    incidentes = [i for i in datos["incidentes"] if _es_su_incidente(f, i) and (alcance is None or alcance.incidente(i))]
    vivos = [i for i in incidentes if i.status in ABIERTOS and i.parent_id is None]
    estado_slo = datos["slos"].get(f.check_url) if f.check_url else None
    conocidos = [r for r in nube if r.in_iac_state is not None]
    en_iac = round(sum(1 for r in conocidos if r.in_iac_state) / len(conocidos) * 100) if conocidos else None
    obligatorias = {t.lower() for t in datos["obligatorias"]}
    sin_tags = [r for r in nube if obligatorias - {k.lower() for k in (r.tags or {})}]
    graves = sev["critica"] + sev["alta"]
    criticos = [i for i in vivos if i.severity == "critica"]

    controles = [
        _control("dueno", "Tiene dueño", bool(f.owner), f.owner or "Sin dueño", "Asigna una persona o un equipo responsable."),
        _control("repo", "Repositorio enlazado", bool(f.repo_url), f.repo_url or "Sin repositorio", "Agrega la URL del repositorio."),
        _control("runbook", "Runbook enlazado", bool(f.runbook_url), f.runbook_url or "Sin runbook", "Escribe el runbook y agrega su URL."),
        _control("iac", "Recursos en Terraform", None if en_iac is None else en_iac >= IAC_MINIMO,
                 "Sin recursos de nube con dato de Terraform" if en_iac is None else f"{en_iac} % (mínimo {IAC_MINIMO} %)",
                 "Importa lo que falta en Activos → IaC y Terraform."),
        _control("tags", "Tags obligatorias completas", None if not nube else not sin_tags,
                 "Sin recursos de nube" if not nube else f"{len(nube) - len(sin_tags)} de {len(nube)} recursos completos",
                 "Completa las tags en el código de Terraform de: " + ", ".join(r.name for r in sin_tags[:5])),
        _control("hallazgos", "Sin hallazgos críticos ni altos", None if not recursos else graves == 0,
                 "Sin recursos" if not recursos else f"{sev['critica']} críticos, {sev['alta']} altos", "Corrígelos en Riesgo → Hallazgos."),
        _control("slo", "Con SLO y en objetivo", False if estado_slo is None else estado_slo["met"],
                 "Sin chequeo HTTP configurado" if estado_slo is None
                 else "Chequeo sin datos todavía" if estado_slo["met"] is None
                 else f"{estado_slo['availability_pct']} % de disponibilidad",
                 "Agrega su URL en Plataforma → Ajustes → Chequeos HTTP y aquí." if estado_slo is None else "Revisa Operación → SLOs."),
        _control("incidentes", "Sin incidentes críticos abiertos", not criticos, f"{len(criticos)} abiertos", "Atiéndelos en Operación → Incidentes."),
    ]
    cargas = [r for r in recursos if r.provider == "kubernetes" and (r.native_type or "").startswith("apps/")]
    if cargas:
        for id_, regla, nombre, arreglo in CONTROLES_K8S:
            if regla in datos["reglas_desactivadas"]:
                continue
            fallan = sorted(r.name for r in cargas if regla in datos["reglas"].get(r.uid, ()))
            if regla in datos["sin_evidencia_k8s"]:
                controles.append(_control(id_, nombre, None, "Sin dato: actualiza el agente del clúster a 1.5.0", arreglo))
            else:
                controles.append(_control(id_, nombre, not fallan,
                                          f"{len(cargas) - len(fallan)} de {len(cargas)} cargas cumplen"
                                          + (f" (fallan: {', '.join(fallan[:5])})" if fallan else ""), arreglo))
    aplican = [c for c in controles if c["ok"] is not None]
    return {
        "slug": f.slug, **{k: getattr(f, k) for k in CAMPOS}, "updated_by": f.updated_by, "updated_at": f.updated_at.isoformat(),
        "score": round(sum(1 for c in aplican if c["ok"]) / len(aplican) * 100), "passed": sum(1 for c in aplican if c["ok"]),
        "applicable": len(aplican), "checks": controles, "resources_total": len(recursos),
        "cost_30d": round(sum(datos["gasto"].get(r.uid, 0.0) for r in recursos), 2), "findings": dict(sev),
        "incidents_open": len(vivos), "incidents_30d": len([i for i in incidentes if i.parent_id is None]),
        "slo": estado_slo and {k: estado_slo[k] for k in ("availability_pct", "budget_remaining_pct", "met", "burning")},
        "_recursos": recursos, "_incidentes": incidentes,
    }


def _publico(e: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def listar(alcance=None) -> Dict[str, Any]:
    """
    Los servicios con su puntaje y lo que se ve en la nube sin servicio (para un equipo, solo sus servicios).
    Evaluados una vez por minuto y por alcance (plan 15, A2): con 15.000 recursos cada evaluación son ~350 ms de CPU.
    """
    with _lock_listados:  # al vencer, una visita lo recalcula y las demás esperan y lo reusan
        guardado = _listados.get(alcance)
        if guardado is not None and time.monotonic() - guardado[0] <= CACHE_S:
            return guardado[1]
        resultado = _listar(alcance)
        _listados[alcance] = (time.monotonic(), resultado)
        return resultado


def _listar(alcance=None) -> Dict[str, Any]:
    with db.session_scope() as s:
        datos = _datos(s)
        filas = [f for f in s.scalars(select(Service).order_by(Service.name)) if alcance is None or _visible(f, alcance)]
        servicios = [_publico(_evaluar(f, datos, alcance)) for f in filas]
        if alcance is not None:
            return {"items": servicios, "suggested": []}
        proyectos = {f.project.lower() for f in filas if f.project}
        espacios = {(f.cluster, f.namespace) for f in filas if f.cluster}
        excluidos = {n.strip() for n in os.getenv("K8S_EXCLUDED_NAMESPACES", SISTEMA_POR_DEFECTO).split(",")}
        por_proyecto: Counter = Counter()
        por_espacio: Counter = Counter()
        for p, rs in datos["por_proyecto"].items():
            if p not in proyectos:
                por_proyecto[_tag(rs[0].tags, "project")] += len(rs)
        for (cuenta, ns), rs in datos["por_espacio"].items():
            cluster = cuenta.split("/", 1)[-1]
            if ns and ns not in excluidos and (cluster, ns) not in espacios:
                por_espacio[(cluster, ns)] += len(rs)
    sugeridos = [{"project": p, "cluster": None, "namespace": None, "resources": n} for p, n in por_proyecto.most_common(20)]
    sugeridos += [{"project": None, "cluster": c, "namespace": ns, "resources": n} for (c, ns), n in por_espacio.most_common(20)]
    return {"items": servicios, "suggested": sugeridos}


def detalle(slug: str, alcance=None) -> Dict[str, Any]:
    with db.session_scope() as s:
        f = s.scalar(select(Service).where(Service.slug == slug))
        if f is None or (alcance is not None and not _visible(f, alcance)):
            raise NoExiste(slug)
        datos = _datos(s)
        e = _evaluar(f, datos, alcance)
        recursos = sorted(e["_recursos"], key=lambda r: -datos["gasto"].get(r.uid, 0.0))
        return {**_publico(e),
                "resources": [{"uid": r.uid, "name": r.name, "provider": r.provider, "type": r.canonical_type or r.native_type,
                               "in_iac": r.in_iac_state, "cost_30d": round(datos["gasto"].get(r.uid, 0.0), 2),
                               "findings": sum(datos["hallazgos"].get(r.uid, {}).values())} for r in recursos[:50]],
                "incidents": [{"id": i.id, "title": i.title, "severity": i.severity, "status": i.status,
                               "opened_at": i.opened_at.isoformat()} for i in e["_incidentes"] if i.parent_id is None][:10]}


def productos(alcance=None) -> Dict[str, Any]:
    """
    Producto → servicios (plan 15, A5): los del catálogo con su puntaje y los microservicios que el inventario descubre por
    su tag Service (o la etiqueta app.kubernetes.io/name) y todavía no tienen servicio, con su dueño. Para un equipo, lo suyo.
    """
    catalogados = listar(alcance)["items"]
    with db.session_scope() as s:
        datos = _datos(s)
    propios = {x for c in catalogados for x in (c["slug"], c["name"].lower())}
    ver = (lambda r: True) if alcance is None else (lambda r: alcance.recurso(  # noqa: E731
        {"provider": r.provider, "account_uid": r.account_uid, "group": r.group_name, "project": _tag(r.tags, "project")}))
    descubiertos: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for nombre, recursos in datos["por_servicio"].items():
        if nombre in propios:
            continue
        for r in filter(ver, recursos):
            producto = _tag(r.tags, "product") or _tag(r.tags, "project") or ""
            d = descubiertos.setdefault((producto.lower(), nombre), {
                "name": _tag(r.tags, "service"), "product": producto or None, "owners": Counter(), "resources": 0, "namespaces": set()})
            d["resources"] += 1
            if _tag(r.tags, "owner"):
                d["owners"][_tag(r.tags, "owner")] += 1
            if r.provider == "kubernetes":
                d["namespaces"].add(f"{r.account_uid.split('/', 1)[-1]}/{r.group_name}")
    por_producto: Dict[str, Dict[str, Any]] = {}

    def producto_de(nombre: Optional[str]) -> Dict[str, Any]:
        clave = (nombre or "").lower()
        return por_producto.setdefault(clave, {"name": nombre or None, "services": [], "discovered": []})

    for c in catalogados:
        producto_de(c.get("product") or c.get("project"))["services"].append(
            {k: c.get(k) for k in ("slug", "name", "owner", "score", "resources_total", "cost_30d", "incidents_open")})
    for d in descubiertos.values():
        producto_de(d["product"])["discovered"].append({
            "name": d["name"], "owner": d["owners"].most_common(1)[0][0] if d["owners"] else None,
            "resources": d["resources"], "namespaces": sorted(d["namespaces"])})
    salida = []
    for p in por_producto.values():
        puntajes = [x["score"] for x in p["services"] if x.get("score") is not None]
        duenos = Counter(x["owner"] for x in p["services"] + p["discovered"] if x.get("owner"))
        salida.append({**p, "score": round(sum(puntajes) / len(puntajes)) if puntajes else None,
                       "owners": [o for o, _ in duenos.most_common(5)],
                       "discovered": sorted(p["discovered"], key=lambda x: -x["resources"])})
    salida.sort(key=lambda p: (p["name"] is None, (p["name"] or "").lower()))
    return {"items": salida}
