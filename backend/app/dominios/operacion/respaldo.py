"""
Postura de respaldo (fase 10.2, plan 16): el paso `respaldo` guarda qué tiene cada recurso de datos para restaurarlo, y con
el BIA de su servicio salen las reglas `dr.*` (las evalúa el paso de hallazgos, con el mismo ciclo de vida que el resto).

Un recurso es de un servicio como en el catálogo (tag Project, producto, tag Service). Si es de varios, manda el más
exigente: el nivel más alto y el RPO más corto.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, select

from app.collectors.common import Contexto, Resultado
from app.compliance.catalog import REGLAS
from app.db.models import BackupPosture, CollectorRun, Service, ServiceContinuity
from app.dominios.activos import catalogo
from app.providers.base import Hallazgo

PASO = "respaldo"
REGLAS_DR = {t: REGLAS[t].id for t in ("dr_sin_respaldo", "dr_respaldo_viejo", "dr_sin_geo", "dr_boveda")}
# Sin respaldo nativo: sin un elemento de Azure Backup no hay de dónde restaurar.
SIN_NATIVO = ("microsoft.compute/virtualmachines", "microsoft.storage/storageaccounts")
MARGEN_MINUTOS = 60  # lo que puede durar el trabajo de respaldo
VIGENCIA = timedelta(hours=36)  # una postura más vieja no es evidencia (el job corre a diario)
ORDEN = {"N1": 0, "N2": 1, "N3": 2}
BORRADO_SUAVE_ACTIVO = ("enabled", "alwayson")


def recolectar(ctx: Contexto, session) -> Resultado:
    leer = getattr(ctx.proveedor, "postura_respaldo", None)
    if leer is None:
        return Resultado(status="parcial", detail={"motivo": "El proveedor no lee la postura de respaldo."})
    cuentas = ctx.cuentas_uid
    filas = leer(cuentas)  # si Resource Graph falla, el paso falla y la postura anterior se conserva (sin evidencia nueva)
    session.execute(delete(BackupPosture).where(BackupPosture.account_uid.in_(cuentas)))
    session.add_all([BackupPosture(
        resource_uid=f["resource_uid"], account_uid=f["account_uid"], name=(f.get("name") or "")[:200] or None, native_type=f["type"],
        kind=f["kind"], protected=f["protected"], source=f["source"], last_backup_at=f["last_backup_at"], last_status=f["last_status"],
        rpo_minutes=f["rpo_minutes"], geo_redundant=f["geo_redundant"], vault=f["vault"], policy=(f.get("policy") or "")[:200] or None,
        details=f["details"], checked_at=ctx.momento) for f in {f["resource_uid"]: f for f in filas}.values()])
    datos = [f for f in filas if f["kind"] == "data"]
    return Resultado(items=len(filas), detail={"data": len(datos), "protected": sum(1 for f in datos if f["protected"]),
                                               "vaults": len(filas) - len(datos)})


def asignacion(s) -> Dict[str, Tuple[Service, ServiceContinuity]]:
    """uid de recurso → (servicio, BIA) más exigente entre los servicios con BIA a los que pertenece."""
    bia = {c.service_id: c for c in s.scalars(select(ServiceContinuity))}
    if not bia:
        return {}
    datos = catalogo._datos(s)
    suyo: Dict[str, Tuple[Service, ServiceContinuity]] = {}
    for f in s.scalars(select(Service).where(Service.id.in_(bia))):
        c = bia[f.id]
        for r in catalogo._suyos(f, datos):
            previo = suyo.get(r.uid)
            if previo is None or (ORDEN[c.tier], c.rpo_minutes) < (ORDEN[previo[1].tier], previo[1].rpo_minutes):
                suyo[r.uid] = (f, c)
    return suyo


def _vigente(s, momento: datetime) -> Optional[bool]:
    """None: el paso nunca corrió (no hay nada que evaluar). False: falló o es viejo: lo de antes no se da por resuelto."""
    corrida = s.scalars(select(CollectorRun).where(CollectorRun.collector == PASO, CollectorRun.status != "en_curso")
                        .order_by(CollectorRun.started_at.desc()).limit(1)).first()
    if corrida is None:
        return None
    inicio = corrida.started_at if corrida.started_at.tzinfo else corrida.started_at.replace(tzinfo=momento.tzinfo)
    return corrida.status in ("ok", "parcial") and momento - inicio <= VIGENCIA


def edad_minutos(p: BackupPosture, momento: datetime) -> Optional[int]:
    if p.last_backup_at is None:
        return None
    ultimo = p.last_backup_at if p.last_backup_at.tzinfo else p.last_backup_at.replace(tzinfo=momento.tzinfo)
    return int((momento - ultimo).total_seconds() // 60)


def _fallas(p: BackupPosture, c: ServiceContinuity, momento: datetime) -> List[str]:
    """Tipos de regla que incumple un recurso de datos de un servicio con BIA."""
    fallas = []
    if not p.protected:
        if c.tier in ("N1", "N2") and p.native_type in SIN_NATIVO:
            fallas.append("dr_sin_respaldo")
    elif p.source == "azure_backup":
        edad = edad_minutos(p, momento)
        if (p.last_status or "").lower() == "failed" or (edad is not None and edad > c.rpo_minutes + MARGEN_MINUTOS):
            fallas.append("dr_respaldo_viejo")
    if c.tier == "N1" and p.geo_redundant is False:
        fallas.append("dr_sin_geo")
    return fallas


def hallazgos(s, momento: datetime) -> Tuple[List[Hallazgo], Set[str]]:
    """Los hallazgos `dr.*` y las reglas sin evidencia (sin una postura reciente no se resuelve ni se abre nada)."""
    vigente = _vigente(s, momento)
    if not vigente:
        return [], set() if vigente is None else set(REGLAS_DR.values())
    suyo = asignacion(s)
    salida: List[Hallazgo] = []
    for p in s.scalars(select(BackupPosture)):
        if p.kind == "vault":
            d = p.details or {}
            if (d.get("immutability") or "").lower() == "disabled" or (d.get("soft_delete") or "").lower() not in BORRADO_SUAVE_ACTIVO:
                salida.append(Hallazgo(rule_id=REGLAS_DR["dr_boveda"], resource_uid=p.resource_uid, account_uid=p.account_uid,
                                       severity=REGLAS["dr_boveda"].severity_default,
                                       details={"name": p.name, "type": p.native_type, **d}))
            continue
        if p.resource_uid not in suyo:
            continue
        f, c = suyo[p.resource_uid]
        for tipo in _fallas(p, c, momento):
            severidad = "media" if tipo == "dr_sin_respaldo" and c.tier == "N2" else REGLAS[tipo].severity_default
            salida.append(Hallazgo(rule_id=REGLAS_DR[tipo], resource_uid=p.resource_uid, account_uid=p.account_uid, severity=severidad,
                                   details={"name": p.name, "type": p.native_type, "service": f.name, "tier": c.tier,
                                            "rpo_minutes": c.rpo_minutes, "last_backup_at": p.last_backup_at.isoformat() if p.last_backup_at else None,
                                            "last_status": p.last_status}))
    return salida, set()


def _fila(p: BackupPosture, c: Optional[ServiceContinuity], momento: datetime) -> Dict[str, Any]:
    edad = edad_minutos(p, momento)
    # RPO real: lo que da la protección (PITR, intervalo de Cosmos) o, con respaldos por instantánea, la edad del último.
    real = p.rpo_minutes if p.rpo_minutes is not None else edad
    return {"resource_uid": p.resource_uid, "name": p.name, "type": p.native_type, "protected": p.protected, "source": p.source,
            "last_backup_at": p.last_backup_at.isoformat() if p.last_backup_at else None, "last_status": p.last_status,
            "rpo_real_minutes": real, "meets_rpo": None if c is None or real is None else real <= c.rpo_minutes,
            "geo_redundant": p.geo_redundant, "vault": p.vault, "policy": p.policy, "details": p.details or {},
            "issues": _fallas(p, c, momento) if c else []}


def por_servicio(s, momento: datetime) -> Dict[int, Dict[str, Any]]:
    """service_id → resumen de su respaldo y sus recursos de datos (para Continuidad)."""
    suyo = asignacion(s)
    if not suyo:
        return {}
    filas: Dict[int, List[Dict[str, Any]]] = {}
    posturas = {p.resource_uid: p for p in s.scalars(select(BackupPosture).where(BackupPosture.kind == "data"))}
    revisado = max((p.checked_at for p in posturas.values()), default=None)
    for uid, (f, c) in suyo.items():
        if uid in posturas:
            filas.setdefault(f.id, []).append(_fila(posturas[uid], c, momento))
    return {sid: {
        "resources": sorted(rs, key=lambda r: (r["protected"] is not False, r["name"] or "")),
        "data": len(rs), "protected": sum(1 for r in rs if r["protected"]),
        "rpo_real_minutes": max((r["rpo_real_minutes"] for r in rs if r["rpo_real_minutes"] is not None), default=None),
        "issues": sum(len(r["issues"]) for r in rs), "checked_at": revisado.isoformat() if revisado else None,
    } for sid, rs in filas.items()}


def bovedas(s) -> List[Dict[str, Any]]:
    return [{"resource_uid": p.resource_uid, "name": p.name, "type": p.native_type, **(p.details or {})}
            for p in s.scalars(select(BackupPosture).where(BackupPosture.kind == "vault").order_by(BackupPosture.name))]
