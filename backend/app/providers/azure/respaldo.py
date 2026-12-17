"""
Postura de respaldo en Azure (fase 10.2, plan 16), leída de Resource Graph en dos consultas para todas las suscripciones:

- `recoveryservicesresources`: elementos protegidos de Azure Backup (bóvedas de Recovery Services) con su último respaldo,
  y las instancias de las bóvedas de Backup (Data Protection).
- `resources`: los recursos de datos con su protección nativa (PITR de Azure SQL, respaldo de Cosmos DB y de los servidores
  flexibles de PostgreSQL y MySQL, replicación de Storage) y las bóvedas con su inmutabilidad y borrado suave.

Solo lectura: no toca ninguna bóveda ni política. Devuelve una fila por recurso de datos y por bóveda; quien la usa decide
con el BIA de cada servicio qué falta.
"""

from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

# Azure SQL respalda el log de transacciones cada 5 a 10 minutos: su RPO de restauración a un punto en el tiempo.
RPO_SQL_MINUTOS = 10

DATOS = ("microsoft.sql/servers/databases", "microsoft.storage/storageaccounts", "microsoft.compute/virtualmachines",
         "microsoft.documentdb/databaseaccounts", "microsoft.dbforpostgresql/flexibleservers", "microsoft.dbformysql/flexibleservers")
BOVEDAS = ("microsoft.recoveryservices/vaults", "microsoft.dataprotection/backupvaults")
GEO_STORAGE = ("GRS", "RAGRS", "GZRS", "RAGZRS")

KQL_ELEMENTOS = """recoveryservicesresources
| where type =~ 'microsoft.recoveryservices/vaults/backupfabrics/protectioncontainers/protecteditems'
    or type =~ 'microsoft.dataprotection/backupvaults/backupinstances'
| extend recurso = tolower(coalesce(tostring(properties.sourceResourceId), tostring(properties.dataSourceInfo.resourceID)))
| project subscriptionId, recurso, boveda = tolower(tostring(split(tolower(id), iff(type =~ 'microsoft.dataprotection/backupvaults/backupinstances', '/backupinstances/', '/backupfabrics/'))[0])),
          ultimo = tostring(properties.lastBackupTime), estado = tostring(properties.lastBackupStatus),
          proteccion = coalesce(tostring(properties.protectionState), tostring(properties.protectionStatus.status)),
          politica = coalesce(tostring(properties.policyName), tostring(properties.policyInfo.name))"""

KQL_RECURSOS = """resources
| where type in~ ({tipos})
| where not(type =~ 'microsoft.sql/servers/databases' and name =~ 'master')
| project subscriptionId, id = tolower(id), name, type = tolower(type),
          sql_redundancia = tostring(properties.currentBackupStorageRedundancy),
          sql_pausa = tostring(properties.status),
          cosmos_respaldo = tostring(properties.backupPolicy.type),
          cosmos_intervalo = toint(properties.backupPolicy.periodicModeProperties.backupIntervalInMinutes),
          cosmos_regiones = array_length(properties.locations),
          flex_retencion = toint(properties.backup.backupRetentionDays),
          flex_geo = tostring(properties.backup.geoRedundantBackup),
          replicacion = tostring(sku.name),
          inmutable = tostring(properties.securitySettings.immutabilitySettings.state),
          borrado_suave = coalesce(tostring(properties.securitySettings.softDeleteSettings.softDeleteState),
                                   tostring(properties.securitySettings.softDeleteSettings.state))""".format(
    tipos=", ".join(f"'{t}'" for t in DATOS + BOVEDAS))


def _fecha(texto: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00")) if texto else None
    except ValueError:
        return None


def _geo_storage(sku: str) -> bool:
    return sku.upper().replace("_", "").replace("STANDARD", "").replace("PREMIUM", "") in GEO_STORAGE


def postura(recursos: List[Dict[str, Any]], elementos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Una fila por recurso de datos y por bóveda. `protected`: tiene algo con qué restaurarlo."""
    por_recurso: Dict[str, Dict[str, Any]] = {}
    for e in elementos:
        if e.get("recurso"):
            previo = por_recurso.get(e["recurso"])
            # Con dos elementos (dos bóvedas), cuenta el de respaldo más reciente.
            if previo is None or str(e.get("ultimo") or "") > str(previo.get("ultimo") or ""):
                por_recurso[e["recurso"]] = e
    filas = []
    for r in recursos:
        tipo, base = r["type"], {"resource_id": r["id"], "subscription": str(r.get("subscriptionId") or "").lower(), "name": r.get("name"),
                                 "type": r["type"]}
        if tipo in BOVEDAS:
            filas.append({**base, "kind": "vault", "protected": None, "source": None, "last_backup_at": None, "last_status": None,
                          "rpo_minutes": None, "geo_redundant": None, "vault": None, "policy": None,
                          "details": {"immutability": r.get("inmutable") or "Disabled", "soft_delete": r.get("borrado_suave") or "Disabled"}})
            continue
        e = por_recurso.get(r["id"])
        fila = {**base, "kind": "data", "protected": False, "source": None, "last_backup_at": None, "last_status": None,
                "rpo_minutes": None, "geo_redundant": None, "vault": None, "policy": None, "details": {}}
        if e is not None and (e.get("proteccion") or "").lower() not in ("protectionstopped", "notprotected", "protectionstoppedwithdata"):
            fila.update(protected=True, source="azure_backup", last_backup_at=_fecha(e.get("ultimo")), last_status=e.get("estado") or None,
                        vault=e.get("boveda") or None, policy=e.get("politica") or None)
        if tipo == "microsoft.sql/servers/databases":
            redundancia = r.get("sql_redundancia") or ""
            fila.update(geo_redundant=redundancia.lower() in ("geo", "geozone"), details={"backup_redundancy": redundancia or None})
            if not fila["protected"]:
                fila.update(protected=True, source="sql_pitr", rpo_minutes=RPO_SQL_MINUTOS)
        elif tipo == "microsoft.documentdb/databaseaccounts":
            modo = r.get("cosmos_respaldo") or "Periodic"
            fila.update(protected=True, source=f"cosmos_{modo.lower()}", geo_redundant=(r.get("cosmos_regiones") or 1) > 1,
                        rpo_minutes=r.get("cosmos_intervalo") if modo.lower() == "periodic" else None)
        elif tipo in ("microsoft.dbforpostgresql/flexibleservers", "microsoft.dbformysql/flexibleservers"):
            fila.update(protected=True, source=fila["source"] or "flexible", geo_redundant=(r.get("flex_geo") or "").lower() == "enabled",
                        details={"retention_days": r.get("flex_retencion")})
        elif tipo == "microsoft.storage/storageaccounts":
            fila.update(geo_redundant=_geo_storage(r.get("replicacion") or ""), details={"replication": r.get("replicacion") or None})
        filas.append(fila)
    return filas


def leer(consultar: Callable[[str], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """`consultar(kql)`: Resource Graph sobre las suscripciones; lanza si falla (sin datos no hay postura)."""
    return postura(consultar(KQL_RECURSOS), consultar(KQL_ELEMENTOS))
