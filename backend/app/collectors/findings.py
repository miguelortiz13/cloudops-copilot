"""
Recolector de hallazgos y su ciclo de vida.

Estados: abierto -> asumido -> resuelto, o aceptado (riesgo aceptado hasta
`accepted_until`). En cada ejecucion:

- Detectado y no existia: se crea `abierto` (evento "detectado").
- Detectado y estaba `resuelto`: vuelve a `abierto` (evento "reabierto").
- Detectado, `aceptado` y la aceptacion vencio: vuelve a `abierto` ("vencido").
- No detectado y estaba abierto, asumido o aceptado: pasa a `resuelto`
  (evento "resuelto"). Solo si la consulta de su regla respondio: una consulta
  fallida no es evidencia de que el problema desaparecio.
- Su regla esta desactivada (Plataforma → Ajustes → Riesgo): no se crea, y el
  que estaba activo pasa a `resuelto` con esa nota.

Cada hallazgo es unico por (regla, recurso). El proveedor decide que es "el
recurso" (en Azure, la regla de seguridad concreta de un NSG) y que reglas no
pudo evaluar: el recolector no sabe de que nube vienen.
"""

from typing import Dict, List, Optional, Tuple

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.collectors.common import Contexto, Resultado
from app.core import ajustes
from app.compliance.catalog import POR_ID, REGLAS, frameworks_json
from app.db.models import Finding, FindingEvent, Rule
from app.providers.base import Hallazgo

ACTOR = "recolector"
ACTIVOS = ("abierto", "asumido", "aceptado")


def _sincronizar_reglas(session: Session, externas: Optional[Dict[str, Dict]] = None) -> None:
    """
    El catalogo (app/compliance/catalog.py) es la fuente de verdad de `rules`; las reglas de Defender for Cloud y Azure
    Policy (plan 15, A4) las describe su fuente en cada recolección.
    """
    existentes = {r.id: r for r in session.scalars(select(Rule))}
    propias = {regla.id: dict(capability=regla.capability, title=regla.title, severity_default=regla.severity_default,
                              remediation=regla.remediation, description=regla.description, detection=regla.detection,
                              frameworks=frameworks_json(regla), reference_urls=list(regla.references)) for regla in REGLAS.values()}
    de_fuera = {rid: {**{k: c.get(k) for k in ("capability", "title", "severity_default", "remediation", "description", "detection")},
                      "title": str(c.get("title") or rid)[:300], "frameworks": {}, "reference_urls": []}
                for rid, c in (externas or {}).items()}
    for regla_id, campos in {**de_fuera, **propias}.items():
        fila = existentes.get(regla_id)
        if fila is None:
            session.add(Rule(id=regla_id, **campos))
        else:
            for campo, valor in campos.items():
                setattr(fila, campo, valor)
    session.flush()


def _insertar_nuevos(session: Session, nuevos: List[Tuple[str, str, Hallazgo]], cuentas, momento) -> None:
    """
    Los hallazgos nuevos y su evento "detectado" en tres operaciones, no dos viajes por hallazgo (plan 15, A3): la
    primera carga de un tenant grande son miles (2.700 con 15.000 recursos: 35 s en SQL Server fila por fila).
    """
    if not nuevos:
        return
    session.execute(insert(Finding), [
        {"rule_id": r, "resource_uid": u, "account_uid": h.account_uid, "severity": h.severity, "status": "abierto",
         "details": dict(h.details), "first_seen": momento, "last_seen": momento} for r, u, h in nuevos])
    claves = {(r, u) for r, u, _ in nuevos}
    ids = {(r, u): i for i, r, u in session.execute(select(Finding.id, Finding.rule_id, Finding.resource_uid).where(
        Finding.account_uid.in_(cuentas), Finding.first_seen == momento)) if (r, u) in claves}
    session.execute(insert(FindingEvent), [
        {"finding_id": ids[(r, u)], "at": momento, "kind": "detectado", "from_status": None, "to_status": "abierto", "actor": ACTOR,
         "note": None} for r, u, _ in nuevos])


def recolectar(ctx: Contexto, session: Session) -> Resultado:
    momento = ctx.momento
    hoy = momento.date()
    resultado = ctx.proveedor.evaluar_reglas(ctx.cuentas_uid)
    externas = dict(resultado.reglas_externas)
    _sincronizar_reglas(session, externas)
    reglas_sin_evidencia = set(resultado.reglas_sin_evidencia)
    todos = list(resultado.hallazgos)
    # Continuidad (fase 10.2): las reglas dr.* salen de la postura de respaldo y del BIA, no de una consulta a la nube.
    if ctx.proveedor is not None and getattr(ctx.proveedor, "postura_respaldo", None):
        from app.dominios.operacion import respaldo
        dr, dr_sin_evidencia = respaldo.hallazgos(session, momento)
        todos += dr
        reglas_sin_evidencia |= dr_sin_evidencia
    fuentes_caidas = tuple(f"{f}:" for f in resultado.fuentes_sin_evidencia)
    desactivadas = set(ajustes.seccion("riesgo")["reglas_desactivadas"])

    detectados: Dict[Tuple[str, str], Hallazgo] = {}
    for h in todos:
        if (h.rule_id in POR_ID or h.rule_id in externas) and h.rule_id not in desactivadas:
            detectados[(h.rule_id, h.resource_uid)] = h

    cuentas = ctx.cuentas_uid
    existentes: Dict[Tuple[str, str], Finding] = {
        (f.rule_id, f.resource_uid): f
        for f in session.scalars(select(Finding).where(Finding.account_uid.in_(cuentas)))
    }

    conteo = {"nuevos": 0, "reabiertos": 0, "vencidos": 0, "resueltos": 0, "desactivados": 0}

    def evento(hallazgo: Finding, tipo: str, desde, hasta, nota=None):
        session.add(FindingEvent(finding_id=hallazgo.id, at=momento, kind=tipo, from_status=desde,
                                 to_status=hasta, actor=ACTOR, note=nota))

    nuevos: List[Tuple[str, str, Hallazgo]] = []
    for (regla_id, uid), item in detectados.items():
        detalle = dict(item.details)
        hallazgo = existentes.get((regla_id, uid))
        if hallazgo is None:
            nuevos.append((regla_id, uid, item))
            continue

        hallazgo.last_seen = momento
        hallazgo.severity = item.severity or hallazgo.severity
        hallazgo.details = detalle
        if hallazgo.status == "resuelto":
            evento(hallazgo, "reabierto", "resuelto", "abierto")
            hallazgo.status, hallazgo.resolved_at = "abierto", None
            conteo["reabiertos"] += 1
        elif hallazgo.status == "aceptado" and hallazgo.accepted_until and hallazgo.accepted_until < hoy:
            evento(hallazgo, "vencido", "aceptado", "abierto",
                   f"La aceptación del riesgo venció el {hallazgo.accepted_until.isoformat()}.")
            hallazgo.status, hallazgo.accepted_until = "abierto", None
            conteo["vencidos"] += 1

    for clave, hallazgo in existentes.items():
        if clave in detectados or hallazgo.status not in ACTIVOS:
            continue
        if hallazgo.rule_id in desactivadas:
            evento(hallazgo, "resuelto", hallazgo.status, "resuelto", "Su regla se desactivó en Plataforma → Ajustes → Riesgo.")
            hallazgo.status, hallazgo.resolved_at = "resuelto", momento
            conteo["desactivados"] += 1
            continue
        if hallazgo.rule_id in reglas_sin_evidencia or hallazgo.rule_id.startswith(fuentes_caidas or ("\0",)):
            continue
        evento(hallazgo, "resuelto", hallazgo.status, "resuelto", "Ya no se detecta.")
        hallazgo.status, hallazgo.resolved_at = "resuelto", momento
        conteo["resueltos"] += 1

    _insertar_nuevos(session, nuevos, cuentas, momento)
    conteo["nuevos"] = len(nuevos)
    session.flush()
    abiertos = session.scalar(select(func.count()).select_from(Finding).where(
        Finding.account_uid.in_(cuentas), Finding.status.in_(("abierto", "asumido"))))
    return Resultado(
        items=len(detectados),
        status="parcial" if reglas_sin_evidencia or fuentes_caidas else "ok",
        detail={**conteo, "rules_without_evidence": sorted(reglas_sin_evidencia), "open": abiertos,
                "external_rules": len(externas), "sources_without_evidence": sorted(resultado.fuentes_sin_evidencia)},
    )
