"""
Hallazgos de las fuentes que la empresa ya tiene (plan 15, A4): recomendaciones de **Defender for Cloud** y recursos
**no conformes con Azure Policy**, leídos de Resource Graph (`securityresources`, `policyresources`) para todas las
suscripciones en una consulta. Entran al mismo ciclo de vida que las reglas propias (asumir, aceptar el riesgo, resolver
solo) con reglas `defender:<clave>` y `policy:<definición>`.

- Sin duplicar: con Defender y Policy a la vez, los estados de la iniciativa de Defender (`SecurityCenterBuiltIn`) de una
  suscripción no entran por Policy si Defender devolvió recomendaciones de esa suscripción (ya las reporta él). Sin
  recomendaciones (Defender sin habilitar), entran por Policy: no se pierden. Las reglas propias que Defender cubra se apagan en
  *Plataforma → Ajustes → Riesgo*.
- Si una fuente no responde, sus hallazgos previos no se dan por resueltos (`fuentes_sin_evidencia`).
- El nombre y la descripción de cada definición de Policy salen de su definición (una consulta por definición distinta).
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

INICIATIVA_DEFENDER = "securitycenterbuiltin"
SEVERIDAD_DEFENDER = {"high": "alta", "medium": "media", "low": "baja"}

KQL_DEFENDER = """securityresources
| where type == 'microsoft.security/assessments' and tostring(properties.status.code) == 'Unhealthy'
| project subscriptionId, recurso = tolower(tostring(properties.resourceDetails.Id)), clave = name,
          titulo = tostring(properties.displayName), severidad = tostring(properties.metadata.severity),
          remediacion = tostring(properties.metadata.remediationDescription), descripcion = tostring(properties.metadata.description)"""

KQL_POLICY = """policyresources
| where type == 'microsoft.policyinsights/policystates' and tostring(properties.complianceState) == 'NonCompliant'
| project subscriptionId, recurso = tolower(tostring(properties.resourceId)), definicion = tostring(properties.policyDefinitionName),
          definicion_id = tostring(properties.policyDefinitionId), asignacion = tostring(properties.policyAssignmentName),
          referencia = tostring(properties.policyDefinitionReferenceId)"""


@dataclass
class Externos:
    hallazgos: List[Dict[str, Any]] = field(default_factory=list)  # rule_id, resource_id, subscription, severity, details
    reglas: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # rule_id -> capability, title, severity_default, ...
    fuentes_sin_evidencia: Set[str] = field(default_factory=set)  # "defender", "policy"


def leer(fuentes: Sequence[str], consultar: Callable[[str], List[Dict[str, Any]]],
         definicion: Callable[[str], Optional[Dict[str, Any]]]) -> Externos:
    """`consultar(kql)`: Resource Graph sobre las suscripciones, lanza si falla. `definicion(id)`: la definición de Policy o None."""
    r = Externos()
    con_defender: Set[str] = set()  # suscripciones de las que Defender sí respondió con recomendaciones
    if "defender" in fuentes:
        try:
            for f in consultar(KQL_DEFENDER):
                regla = f"defender:{f['clave']}"
                r.reglas.setdefault(regla, {
                    "capability": "defender", "title": f["titulo"] or f["clave"],
                    "severity_default": SEVERIDAD_DEFENDER.get((f.get("severidad") or "").lower(), "media"),
                    "remediation": f.get("remediacion") or None, "description": f.get("descripcion") or None,
                    "detection": "Recomendación de Microsoft Defender for Cloud (Resource Graph, securityresources)."})
                r.hallazgos.append({"rule_id": regla, "resource_id": f["recurso"], "subscription": f["subscriptionId"],
                                    "severity": r.reglas[regla]["severity_default"], "details": {"fuente": "Defender for Cloud"}})
                con_defender.add(str(f["subscriptionId"]).lower())
        except Exception as exc:  # noqa: BLE001 — una fuente caída no tumba la recolección ni resuelve lo suyo
            print(f"[hallazgos] Defender for Cloud no respondió: {exc}")
            r.fuentes_sin_evidencia.add("defender")
    if "policy" in fuentes:
        try:
            filas = consultar(KQL_POLICY)
            nombres: Dict[str, Optional[Dict[str, Any]]] = {}
            for f in filas:
                if (f.get("asignacion") or "").lower() == INICIATIVA_DEFENDER and str(f["subscriptionId"]).lower() in con_defender:
                    continue  # Defender ya la reporta como recomendación
                regla = f"policy:{f['definicion']}"
                if regla not in r.reglas:
                    if f["definicion_id"] not in nombres:
                        nombres[f["definicion_id"]] = definicion(f["definicion_id"])
                    d = nombres[f["definicion_id"]] or {}
                    r.reglas[regla] = {"capability": "policy", "title": d.get("displayName") or f.get("referencia") or f["definicion"],
                                       "severity_default": "media", "remediation": None, "description": d.get("description"),
                                       "detection": f"Azure Policy: recurso no conforme (asignación {f.get('asignacion')})."}
                r.hallazgos.append({"rule_id": regla, "resource_id": f["recurso"], "subscription": f["subscriptionId"],
                                    "severity": "media", "details": {"fuente": "Azure Policy", "asignacion": f.get("asignacion")}})
        except Exception as exc:  # noqa: BLE001
            print(f"[hallazgos] Azure Policy no respondió: {exc}")
            r.fuentes_sin_evidencia.add("policy")
    return r
