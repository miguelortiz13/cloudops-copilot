"""
Continuidad de los servicios (fase 10.1, plan 16): el BIA de la empresa cargado por servicio y la brecha entre lo
documentado y lo demostrado.

El BIA, el BCP y el DRP suelen existir solo como documentos. Aquí cada servicio guarda su nivel, RTO, RPO y MTPD con
la referencia a la sección del BIA y del DRP de donde salen; lo que se haya verificado (respaldo real, 10.2) y probado
(pruebas de restauración, 10.4) se suma después. El estado de cada servicio dice cuánto de su objetivo está demostrado.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.db import engine as db
from app.db.models import Service, ServiceContinuity
from app.dominios.activos import catalogo

NIVELES = ("N1", "N2", "N3")
MAX_MINUTOS = 365 * 24 * 60
REVISION_DIAS = 365  # el BIA se revisa al menos una vez al año (ISO 22301, 8.2.2)


class Invalido(ValueError):
    pass


def minutos(valor: Any, campo: str, cero: bool = False) -> Optional[int]:
    """'90', '90m', '4h', '1d', '1,5h' -> minutos. Vacío -> None."""
    if valor is None or str(valor).strip() == "":
        return None
    texto = str(valor).strip().lower().replace(",", ".").replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(m|min|h|d)?", texto)
    if not m:
        raise Invalido(f"{campo}: {valor!r} no es un tiempo (usa minutos o 30m, 4h, 1d).")
    n = float(m.group(1)) * {"m": 1, "min": 1, "h": 60, "d": 1440, None: 1}[m.group(2)]
    if n != int(n) or not (0 if cero else 1) <= n <= MAX_MINUTOS:
        raise Invalido(f"{campo}: {valor!r} fuera de rango (minutos enteros, hasta un año).")
    return int(n)


def _texto(valor: Any, largo: int) -> Optional[str]:
    t = str(valor or "").strip()
    return t[:largo] or None


def _si(valor: Any) -> bool:
    return str(valor or "").strip().lower() in ("1", "si", "sí", "true", "x", "yes", "salud")


def _fecha(valor: Any) -> Optional[date]:
    if isinstance(valor, date):
        return valor
    t = str(valor or "").strip()
    if not t:
        return None
    try:
        d = date.fromisoformat(t)
    except ValueError:
        raise Invalido(f"Fecha de revisión {t!r}: usa AAAA-MM-DD.")
    if d > date.today():
        raise Invalido("La fecha de revisión no puede ser futura.")
    return d


def validar(datos: Dict[str, Any]) -> Dict[str, Any]:
    """Los campos del BIA de un servicio, normalizados. Invalido si algo no cuadra."""
    nivel = str(datos.get("tier") or "").strip().upper()
    if nivel not in NIVELES:
        raise Invalido(f"Nivel {datos.get('tier')!r}: usa N1, N2 o N3.")
    rto, rpo = minutos(datos.get("rto"), "RTO"), minutos(datos.get("rpo"), "RPO", cero=True)
    if rto is None or rpo is None:
        raise Invalido("RTO y RPO son obligatorios.")
    mtpd = minutos(datos.get("mtpd"), "MTPD")
    if mtpd is not None and mtpd < rto:
        raise Invalido("El MTPD no puede ser menor que el RTO: el servicio volvería después de lo tolerable.")
    dependencias = datos.get("depends_on") or []
    if isinstance(dependencias, str):
        dependencias = [d for d in re.split(r"[;,|]", dependencias)]
    return {"tier": nivel, "rto_minutes": rto, "rpo_minutes": rpo, "mtpd_minutes": mtpd,
            "health_sector": bool(datos.get("health_sector")) if isinstance(datos.get("health_sector"), bool) else _si(datos.get("health_sector")),
            "depends_on": sorted({catalogo._slug(d) for d in dependencias if catalogo._slug(str(d))}),
            "bia_ref": _texto(datos.get("bia_ref"), 200), "drp_ref": _texto(datos.get("drp_ref"), 300),
            "reviewed_at": _fecha(datos.get("reviewed_at"))}


def guardar(slug: str, datos: Dict[str, Any], actor: str) -> None:
    d = validar(datos)
    with db.session_scope() as s:
        servicio = s.scalar(select(Service).where(Service.slug == slug))
        if servicio is None:
            raise catalogo.NoExiste(slug)
        _comprobar_dependencias(s, slug, d["depends_on"], set())
        _escribir(s, servicio.id, d, actor)


def borrar(slug: str) -> None:
    with db.session_scope() as s:
        servicio = s.scalar(select(Service).where(Service.slug == slug))
        fila = servicio and s.get(ServiceContinuity, servicio.id)
        if fila is None:
            raise catalogo.NoExiste(slug)
        s.delete(fila)


def _escribir(s, service_id: int, d: Dict[str, Any], actor: str) -> None:
    fila = s.get(ServiceContinuity, service_id)
    if fila is None:
        fila = ServiceContinuity(service_id=service_id)
        s.add(fila)
    for k, v in d.items():
        setattr(fila, k, v)
    fila.updated_by, fila.updated_at = actor, datetime.now(timezone.utc)


def _comprobar_dependencias(s, slug: str, dependencias: List[str], nuevos: set) -> None:
    if slug in dependencias:
        raise Invalido("Un servicio no puede depender de sí mismo.")
    existen = set(s.scalars(select(Service.slug).where(Service.slug.in_(dependencias)))) if dependencias else set()
    faltan = [d for d in dependencias if d not in existen and d not in nuevos]
    if faltan:
        raise Invalido(f"Depende de servicios que no están en el catálogo: {', '.join(faltan)}.")


# ---------------------------------------------------------------- importar el BIA

COLUMNAS = {  # encabezado normalizado -> campo
    "servicio": "name", "service": "name", "nombre": "name", "proyecto": "project", "project": "project",
    "nivel": "tier", "tier": "tier", "criticidad": "tier", "rto": "rto", "rpo": "rpo", "mtpd": "mtpd", "mtd": "mtpd",
    "salud": "health_sector", "sector_salud": "health_sector", "depende_de": "depends_on", "dependencias": "depends_on",
    "ref_bia": "bia_ref", "bia": "bia_ref", "ref_drp": "drp_ref", "drp": "drp_ref", "revisado": "reviewed_at",
    "revision": "reviewed_at", "dueno": "owner", "responsable": "owner",
}


def _clave(encabezado: str) -> str:
    plano = unicodedata.normalize("NFKD", str(encabezado).strip().lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plano).strip("_")


def importar(filas: List[Dict[str, Any]], actor: str, aplicar: bool) -> Dict[str, Any]:
    """
    Carga el BIA de una vez: una fila por servicio. Un servicio que no está en el catálogo se crea si la fila trae su
    proyecto (la tag Project). Todo o nada: con un error no se guarda ninguna fila. Sin `aplicar`, solo la vista previa.
    """
    if not filas:
        raise Invalido("El archivo no tiene filas.")
    if len(filas) > 500:
        raise Invalido("Hasta 500 servicios por importación.")
    normalizadas = [{COLUMNAS[_clave(k)]: v for k, v in f.items() if _clave(k) in COLUMNAS} for f in filas]
    errores: List[Dict[str, Any]] = []
    plan: List[Tuple[int, str, Dict[str, Any], Dict[str, Any], bool]] = []
    with db.session_scope() as s:
        existentes = {sv.slug: sv for sv in s.scalars(select(Service))}
        vistos: Dict[str, int] = {}
        for n, f in enumerate(normalizadas, start=2):  # la fila 1 es el encabezado
            nombre = str(f.get("name") or "").strip()
            slug = catalogo._slug(nombre)
            try:
                if not slug:
                    raise Invalido("Falta el nombre del servicio.")
                if slug in vistos:
                    raise Invalido(f"Repite el servicio de la fila {vistos[slug]}.")
                vistos[slug] = n
                bia = validar(f)
                nuevo = slug not in existentes
                if nuevo and not str(f.get("project") or "").strip():
                    raise Invalido("No está en el catálogo: agrega su proyecto (tag Project) para crearlo.")
                plan.append((n, slug, bia, {"name": nombre, "project": f.get("project"), "owner": f.get("owner")}, nuevo))
            except Invalido as exc:
                errores.append({"row": n, "service": nombre or None, "error": str(exc)})
        nuevos = {slug for _, slug, _, _, es_nuevo in plan if es_nuevo}
        for n, slug, bia, _, _ in plan:
            try:
                _comprobar_dependencias(s, slug, bia["depends_on"], nuevos)
            except Invalido as exc:
                errores.append({"row": n, "service": slug, "error": str(exc)})
        resumen = {"create": sorted(slug for _, slug, _, _, nuevo in plan if nuevo),
                   "update": sorted(slug for _, slug, _, _, nuevo in plan if not nuevo),
                   "errors": sorted(errores, key=lambda e: e["row"]), "applied": False}
        if not aplicar or errores:
            return resumen
        for _, slug, bia, servicio, nuevo in plan:
            if nuevo:
                limpios = catalogo._limpios(servicio)
                fila = Service(slug=slug, updated_by=actor, updated_at=datetime.now(timezone.utc), **limpios)
                s.add(fila)
                s.flush()
                existentes[slug] = fila
            _escribir(s, existentes[slug].id, bia, actor)
    catalogo._olvidar()
    return {**resumen, "applied": True}


# ---------------------------------------------------------------- estado: documentado contra demostrado

def _observaciones(c: ServiceContinuity, por_slug: Dict[str, Tuple[Service, Optional[ServiceContinuity]]]) -> List[str]:
    notas = []
    for dep in c.depends_on or []:
        otro = por_slug.get(dep)
        if otro is None:
            notas.append(f"Depende de {dep}, que ya no está en el catálogo.")
        elif otro[1] is None:
            notas.append(f"Depende de {otro[0].name}, que no tiene BIA.")
        elif otro[1].rto_minutes > c.rto_minutes:
            notas.append(f"Depende de {otro[0].name}, que recupera en {_legible(otro[1].rto_minutes)}: no alcanza su RTO de "
                         f"{_legible(c.rto_minutes)}.")
    return notas


def _legible(m: int) -> str:
    return f"{m // 1440} d" if m % 1440 == 0 else f"{m // 60} h" if m % 60 == 0 else f"{m} min"


def estado() -> Dict[str, Any]:
    from app.dominios.operacion import respaldo

    hoy, momento = date.today(), datetime.now(timezone.utc)
    with db.session_scope() as s:
        copias = respaldo.por_servicio(s, momento)
        bovedas = respaldo.bovedas(s)
        servicios = list(s.scalars(select(Service).order_by(Service.name)))
        bia = {c.service_id: c for c in s.scalars(select(ServiceContinuity))}
        por_slug = {sv.slug: (sv, bia.get(sv.id)) for sv in servicios}
        items = []
        for sv in servicios:
            c = bia.get(sv.id)
            base = {"slug": sv.slug, "name": sv.name, "owner": sv.owner}
            if c is None:
                items.append({**base, "status": "sin_bia"})
                continue
            vencida = c.reviewed_at is None or c.reviewed_at < hoy - timedelta(days=REVISION_DIAS)
            items.append({
                **base, "status": "documentado",  # 10.2 suma "respaldo_verificado" y 10.4 "probado"
                "tier": c.tier, "rto_minutes": c.rto_minutes, "rpo_minutes": c.rpo_minutes, "mtpd_minutes": c.mtpd_minutes,
                "health_sector": c.health_sector, "depends_on": c.depends_on or [], "bia_ref": c.bia_ref, "drp_ref": c.drp_ref,
                "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None, "review_overdue": vencida,
                "backup": copias.get(sv.id), "last_test": None, "notes": _observaciones(c, por_slug),
                "updated_by": c.updated_by, "updated_at": c.updated_at.isoformat(),
            })
    con_bia = [i for i in items if i["status"] != "sin_bia"]
    orden = {n: k for k, n in enumerate(NIVELES)}
    items.sort(key=lambda i: (orden.get(i.get("tier"), 9), i["name"].lower()))
    return {
        "items": items,
        "summary": {
            "services": len(items), "with_bia": len(con_bia), "without_bia": len(items) - len(con_bia),
            "by_tier": {n: sum(1 for i in con_bia if i["tier"] == n) for n in NIVELES},
            "documented_only": sum(1 for i in con_bia if i["status"] == "documentado"),
            "tested": sum(1 for i in con_bia if i["status"] == "probado"),
            "review_overdue": sum(1 for i in con_bia if i["review_overdue"]),
            "health_sector": sum(1 for i in con_bia if i["health_sector"]),
            "with_notes": sum(1 for i in con_bia if i["notes"]),
            "backup_issues": sum((i["backup"] or {}).get("issues", 0) for i in con_bia),
            "unprotected": sum((i["backup"] or {}).get("data", 0) - (i["backup"] or {}).get("protected", 0) for i in con_bia),
        },
        "vaults": bovedas,
    }
