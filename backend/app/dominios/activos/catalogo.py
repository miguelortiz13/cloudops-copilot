"""
Catálogo de servicios y scorecards (fase 8.2, plan 13).

Un servicio reconoce lo suyo por la tag `Project` de los recursos, por su clúster y namespace, y por la URL de su
chequeo HTTP. De ahí salen su gasto, hallazgos, incidentes y SLO, y un puntaje de madurez: los controles que
cumple sobre los que le aplican (lo que no aplica o no tiene dato no suma ni resta).
"""

import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select

from app.ai.incidentes import ABIERTOS
from app.collectors import slo
from app.core import ajustes
from app.db import engine as db
from app.db.models import CostDaily, Finding, Incident, Resource, Service
from app.providers.kubernetes.provider import SISTEMA_POR_DEFECTO

DIAS = 30
ACTIVOS = ("abierto", "asumido")
IAC_MINIMO = 90
CAMPOS = ("name", "description", "owner", "repo_url", "runbook_url", "check_url", "project", "cluster", "namespace")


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
    if not (d["project"] or d["cluster"] or d["check_url"]):
        raise ServicioInvalido("Indica cómo se reconoce: la tag Project, el clúster y namespace, o la URL de su chequeo.")
    return d


def guardar(datos: Dict[str, Any], actor: str, slug: Optional[str] = None) -> str:
    """Crea (sin `slug`) o cambia un servicio. Devuelve su slug, que no cambia al renombrarlo."""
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
    with db.session_scope() as s:
        fila = s.scalar(select(Service).where(Service.slug == slug))
        if fila is None:
            raise NoExiste(slug)
        s.delete(fila)


def _cargar(s) -> Dict[str, Any]:
    """Lo que necesitan todos los servicios, leído una vez y cruzado en memoria."""
    # shortcut: cientos de recursos en memoria por consulta; filtrar en la base o cachear si el inventario pasa de miles.
    hasta = s.scalar(select(func.max(CostDaily.charge_date)))
    gasto: Dict[str, float] = {}
    if hasta:
        gasto = {uid: float(c or 0) for uid, c in s.execute(
            select(CostDaily.resource_uid, func.sum(CostDaily.billed_cost)).where(
                CostDaily.charge_date > hasta - timedelta(days=DIAS), CostDaily.resource_uid.is_not(None))
            .group_by(CostDaily.resource_uid))}
    hallazgos: Dict[str, Counter] = {}
    for uid, severidad in s.execute(select(Finding.resource_uid, Finding.severity).where(Finding.status.in_(ACTIVOS))):
        hallazgos.setdefault(uid, Counter())[severidad] += 1
    return {
        "recursos": list(s.scalars(select(Resource).where(Resource.deleted_at.is_(None)))), "gasto": gasto, "hallazgos": hallazgos,
        "incidentes": list(s.scalars(select(Incident).where(
            Incident.opened_at >= datetime.now(timezone.utc) - timedelta(days=DIAS)).order_by(Incident.opened_at.desc()))),
        "slos": {x["url"]: x for x in slo.estado()["items"]},
        "obligatorias": ajustes.seccion("gobierno")["tags_obligatorias"],
    }


def _es_suyo(f: Service, r: Resource) -> bool:
    if f.project and (_tag(r.tags, "project") or "").lower() == f.project.lower():
        return True
    return bool(f.cluster and r.provider == "kubernetes" and r.account_uid == f"kubernetes:cluster/{f.cluster}"
                and r.group_name == f.namespace)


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
    recursos = [r for r in datos["recursos"] if _es_suyo(f, r) and (alcance is None or alcance.recurso(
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
    sin_tags = [r for r in nube if {t.lower() for t in datos["obligatorias"]} - {k.lower() for k in (r.tags or {})}]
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
    """Los servicios con su puntaje y lo que se ve en la nube sin servicio (para un equipo, solo sus servicios)."""
    with db.session_scope() as s:
        datos = _cargar(s)
        filas = [f for f in s.scalars(select(Service).order_by(Service.name)) if alcance is None or _visible(f, alcance)]
        servicios = [_publico(_evaluar(f, datos, alcance)) for f in filas]
        if alcance is not None:
            return {"items": servicios, "suggested": []}
        proyectos = {f.project.lower() for f in filas if f.project}
        espacios = {(f.cluster, f.namespace) for f in filas if f.cluster}
        excluidos = {n.strip() for n in os.getenv("K8S_EXCLUDED_NAMESPACES", SISTEMA_POR_DEFECTO).split(",")}
        por_proyecto: Counter = Counter()
        por_espacio: Counter = Counter()
        for r in datos["recursos"]:
            p = _tag(r.tags, "project")
            if p and p.lower() not in proyectos:
                por_proyecto[p] += 1
            if r.provider == "kubernetes" and r.group_name and r.group_name not in excluidos:
                cluster = r.account_uid.split("/", 1)[-1]
                if (cluster, r.group_name) not in espacios:
                    por_espacio[(cluster, r.group_name)] += 1
    sugeridos = [{"project": p, "cluster": None, "namespace": None, "resources": n} for p, n in por_proyecto.most_common(20)]
    sugeridos += [{"project": None, "cluster": c, "namespace": ns, "resources": n} for (c, ns), n in por_espacio.most_common(20)]
    return {"items": servicios, "suggested": sugeridos}


def detalle(slug: str, alcance=None) -> Dict[str, Any]:
    with db.session_scope() as s:
        f = s.scalar(select(Service).where(Service.slug == slug))
        if f is None or (alcance is not None and not _visible(f, alcance)):
            raise NoExiste(slug)
        datos = _cargar(s)
        e = _evaluar(f, datos, alcance)
        recursos = sorted(e["_recursos"], key=lambda r: -datos["gasto"].get(r.uid, 0.0))
        return {**_publico(e),
                "resources": [{"uid": r.uid, "name": r.name, "provider": r.provider, "type": r.canonical_type or r.native_type,
                               "in_iac": r.in_iac_state, "cost_30d": round(datos["gasto"].get(r.uid, 0.0), 2),
                               "findings": sum(datos["hallazgos"].get(r.uid, {}).values())} for r in recursos[:50]],
                "incidents": [{"id": i.id, "title": i.title, "severity": i.severity, "status": i.status,
                               "opened_at": i.opened_at.isoformat()} for i in e["_incidentes"] if i.parent_id is None][:10]}
