"""
Golden paths (fase 8.3, plan 13): pedir infraestructura desde el panel y recibirla como PR de Terraform en el
repositorio del proyecto, con los módulos de terraform-modules-iac en una versión fija.

- El código sale de plantillas: lo único que escribe quien pide es un nombre corto y opciones de una lista.
- Repositorio, rama, entorno y región de cada proyecto los fija plataforma (`GOLDEN_PATHS`, Terraform).
- Se apoya en la estructura estándar de un proyecto: `module.rg`, `var.owner` y `data.azurerm_client_config.current`.
- Un repositorio público no recibe correos ni el motivo del pedido: el PR lleva el número de solicitud.
- Los guardrails también corren en el PR (check `cloudops/guardrails`): si alguien edita el archivo, se revisa el código
  que quedó (solo módulos de terraform-modules-iac en una versión fija, tags del naming, región del proyecto y nada inseguro).
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.core import ajustes, config
from app.db import engine as db
from app.db.models import GoldenPathRequest as Solicitud
from app.services import github_app

MODULOS = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure"
VERSION = "v0.5.0"
CARPETA = "infra/terraform"
# Las que pone el módulo `naming` en todo lo que crea.
TAGS = {"project", "environment", "owner", "repository", "costcenter", "managedby"}
MAX_EN_CURSO = 3
TAMANOS_GB = (1, 10, 50, 100)
MAX_USD = 5.0

CAMINOS: Dict[str, Dict[str, str]] = {
    "base-de-datos": {"label": "Base de datos SQL", "prefix": "db",
                      "description": "Azure SQL serverless con la oferta gratuita, sin contraseñas: entra una identidad administrada. "
                                     "Al agotar el cupo del mes se pausa, no factura."},
    "almacenamiento": {"label": "Almacenamiento de archivos", "prefix": "st",
                       "description": "Storage con un contenedor privado, solo Entra ID (sin claves), TLS 1.2 y papelera de 7 días."},
    "secretos": {"label": "Bóveda de secretos", "prefix": "kv",
                 "description": "Key Vault con RBAC, borrado suave y protección de purga. Una identidad administrada lee los secretos: "
                                "asígnala a la app que los use. Cobra por operación: centavos al mes."},
    "cola": {"label": "Cola de mensajes", "prefix": "sq",
             "description": "Cola de Storage para trabajo en segundo plano: solo Entra ID (Storage Queue Data Contributor), sin claves."},
    "servicio": {"label": "Servicio (Container App)", "prefix": "ca",
                 "description": "Container App en el entorno del proyecto, con una imagen de ejemplo que el proyecto reemplaza. "
                                "Escala a cero (sin uso no cobra) y tiene su identidad administrada."},
}
# Igual que el módulo naming: el nombre de una Container App no pasa de 32 caracteres.
REGION = {"eastus": "eus", "eastus2": "eus2", "centralus": "cus", "southcentralus": "scus", "northcentralus": "ncus", "westus": "wus",
          "westus2": "wus2", "westus3": "wus3", "canadacentral": "cac", "brazilsouth": "brs", "mexicocentral": "mxc",
          "westeurope": "weu", "northeurope": "neu"}
# Niveles (asistente de solicitudes): lo que cada módulo v0.4.0 permite configurar, con su costo de tabla fija (USD/mes,
# precios de lista aproximados). `args`: valores HCL que se agregan a la llamada al módulo.
# shortcut: tabla fija en el código; pasarla a Plataforma → Ajustes si plataforma necesita cambiar precios o niveles.
NIVELES: Dict[str, Dict[str, Dict[str, Any]]] = {
    "base-de-datos": {
        "S": {"label": "S · Gratis", "usd": 0.0, "puntos": ["1 vCore", "32 GB (oferta gratuita)", "Se pausa al agotar el cupo del mes"],
              "args": [("max_vcores", "1"), ("free_limit_exhaustion_behavior", '"AutoPause"')]},
        "M": {"label": "M · Siempre disponible", "usd": 20.0, "puntos": ["Hasta 2 vCores", "32 GB", "Al agotar el cupo sigue y cobra el exceso"],
              "args": [("max_vcores", "2"), ("free_limit_exhaustion_behavior", '"BillOverUsage"')]},
        "L": {"label": "L · Carga alta", "usd": 80.0, "puntos": ["Hasta 4 vCores", "32 GB", "Al agotar el cupo sigue y cobra el exceso"],
              "args": [("max_vcores", "4"), ("free_limit_exhaustion_behavior", '"BillOverUsage"')]},
    },
    "almacenamiento": {
        "S": {"label": "S · Local", "usd_gb": 0.02, "puntos": ["Tres copias en un datacenter (LRS)", "Papelera de 7 días", "Sin versionado"],
              "args": [("replication_type", '"LRS"'), ("blob_soft_delete_days", "7")]},
        "M": {"label": "M · Zonas", "usd_gb": 0.025, "puntos": ["Copias en tres zonas (ZRS)", "Papelera de 14 días", "Versionado de archivos"],
              "args": [("replication_type", '"ZRS"'), ("blob_soft_delete_days", "14"), ("versioning_enabled", "true")]},
        "L": {"label": "L · Otra región", "usd_gb": 0.045, "puntos": ["Zonas y copia en otra región (GZRS)", "Papelera de 30 días", "Versionado de archivos"],
              "args": [("replication_type", '"GZRS"'), ("blob_soft_delete_days", "30"), ("versioning_enabled", "true")]},
    },
    "cola": {
        "S": {"label": "Estándar", "usd": 0.05, "puntos": ["Storage LRS con una cola", "Solo Entra ID", "Cobra por operación: centavos"],
              "args": [("replication_type", '"LRS"'), ("blob_soft_delete_days", "0")]},
    },
    "secretos": {
        "S": {"label": "Estándar", "usd": 0.05, "puntos": ["RBAC, sin claves", "Protección de purga", "Cobra por operación: centavos"], "args": []},
    },
    "servicio": {
        "S": {"label": "S · Escala a cero", "usd": 0.0, "puntos": ["0,25 vCPU · 0,5 GiB", "0 a 1 réplica (arranque en frío)", "Sin uso no cobra"],
              "args": [("cpu", "0.25"), ("memory", '"0.5Gi"'), ("min_replicas", "0"), ("max_replicas", "1")]},
        "M": {"label": "M · Siempre encendido", "usd": 40.0, "puntos": ["0,5 vCPU · 1 GiB", "1 a 3 réplicas", "Sin arranque en frío"],
              "args": [("cpu", "0.5"), ("memory", '"1Gi"'), ("min_replicas", "1"), ("max_replicas", "3")]},
        "L": {"label": "L · Alta disponibilidad", "usd": 155.0, "puntos": ["1 vCPU · 2 GiB", "2 a 5 réplicas", "Siempre dos réplicas vivas"],
              "args": [("cpu", "1"), ("memory", '"2Gi"'), ("min_replicas", "2"), ("max_replicas", "5")]},
    },
}
# Qué niveles admite cada entorno y desde cuándo hay que justificarlo.
NIVELES_POR_ENTORNO = {"dev": ("S", "M"), "lab": ("S", "M"), "qa": ("S", "M", "L"), "prod": ("S", "M", "L")}
MOTIVO_MINIMO_L = 40  # caracteres: un nivel L se justifica
MAX_USD_SOLICITUD = 200.0
# Conectar un recurso a un servicio: el rol que recibe su identidad (solo estos se aceptan en el PR, ver revisar_codigo).
ROL_DE_CONEXION = {"almacenamiento": "Storage Blob Data Contributor", "secretos": "Key Vault Secrets User", "cola": "Storage Queue Data Contributor"}
ROLES_PERMITIDOS = {"Storage Blob Data Contributor", "Storage Blob Data Reader", "Key Vault Secrets User", "Storage Queue Data Contributor"}
CONEXION = re.compile(r"(stack:)?[a-z][a-z0-9]{2,9}")
REFERENCIA = re.compile(r"module\.[a-z0-9_]+\.principal_id")


class PedidoInvalido(ValueError):
    pass


def _utc(d: Optional[datetime]) -> Optional[datetime]:
    """SQLite devuelve fechas sin zona; SQL Server, con zona."""
    return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d


def proyectos() -> Dict[str, Dict[str, Any]]:
    """Proyecto → {repo, base, environment, location, sql_location, branch_prefix, private}. Lo mal escrito no se ofrece."""
    try:
        datos = json.loads(os.getenv("GOLDEN_PATHS", "") or "{}")
    except ValueError:
        print("[golden-paths] GOLDEN_PATHS no es JSON válido.")
        return {}
    if not isinstance(datos, dict):
        return {}
    salida = {}
    for nombre, p in datos.items():
        if isinstance(p, dict) and _valido(nombre, p):
            salida[nombre] = {"base": "main", "environment": "prod", "branch_prefix": "feature/", "private": False,
                              "sql_location": p["location"], **{k: v for k, v in p.items() if v is not None}}
        else:
            print(f"[golden-paths] Configuración inválida del proyecto {str(nombre)[:40]!r}: no se ofrece.")
    return salida


def _valido(nombre: str, p: Dict[str, Any]) -> bool:
    """Estos valores van dentro de código HCL y de rutas del API de GitHub."""
    return bool(
        re.fullmatch(r"[a-z][a-z0-9]{1,14}", nombre)
        # GitHub dueño/repo o Azure DevOps org/proyecto/repo (plan 15, A6)
        and re.fullmatch(r"[A-Za-z0-9-]+/([A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+", str(p.get("repo", "")))
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,60}", str(p.get("base") or "main"))
        and re.fullmatch(r"[A-Za-z0-9/-]{0,30}", str(p.get("branch_prefix") if p.get("branch_prefix") is not None else "feature/"))
        and (p.get("environment") or "prod") in ("dev", "qa", "prod", "lab")
        and all(re.fullmatch(r"[a-z0-9]{3,30}", str(x)) for x in (p.get("location", ""), p.get("sql_location") or p.get("location", "")))
        and isinstance(p.get("private", False), bool)
        # Adopción (fase 9.4): el grupo de recursos y las identidades que el proyecto ya tiene, y su presupuesto mensual.
        and re.fullmatch(r"module\.[a-z0-9_]+\.name", str(p.get("resource_group") or "module.rg.name")) is not None
        and all(REFERENCIA.fullmatch(str(x)) for x in (p.get("identities") or []))
        and (p.get("budget_usd") is None or isinstance(p["budget_usd"], (int, float)))
        and re.fullmatch(r"((module\.[a-z0-9_]+)|(data\.azurerm_container_app_environment\.[a-z0-9_]+))\.id",
                         str(p.get("container_app_environment") or "module.x.id")) is not None)


def cliente(repo: str):
    """GitHub (dueño/repo) o Azure DevOps (org/proyecto/repo): la misma interfaz (abrir_pr, revisar_pr, publicar_estado)."""
    from app.services import azure_devops

    return azure_devops if repo.count("/") == 2 else github_app


def caminos_de(p: Dict[str, Any]) -> List[str]:
    """El servicio necesita el entorno de Container Apps del proyecto."""
    return [c for c in CAMINOS if c != "servicio" or p.get("container_app_environment")]


def niveles_de(p: Dict[str, Any]) -> tuple:
    return NIVELES_POR_ENTORNO.get(p["environment"], ("S", "M", "L"))


def de_solicitud(f) -> Dict[str, Any]:
    """
    Lo generado para una solicitud guardada, con `modo` (crear, cambiar o borrar el archivo). Un cambio y una baja
    trabajan sobre el archivo del stack y conservan su número en la tag StackRequest.
    """
    from app.dominios.activos import stacks

    kind = f.kind or "complemento"
    if kind == "complemento":
        return {**generar(f.path, f.project, f.name, f.size_gb, f.id, f.requested_by, f.tier or "S", f.connection), "modo": "crear"}
    if kind == "baja":
        return {"file": stacks.archivo(f.name), "code": None, "modo": "borrar", "guardrails": [], "ok": True, "cost_usd": 0.0}
    if kind in ("stack", "cambio"):
        numero = f.parent_id if kind == "cambio" else f.id
        g = stacks.generar(f.path, f.project, f.name, json.loads(f.manifest), numero, f.requested_by)
        return {**g, "modo": "cambiar" if kind == "cambio" else "crear"}
    return {"file": f.file_path, "code": None, "modo": None}  # especial: el archivo que el equipo vinculó


def puede_pedir(usuario, proyecto: str) -> bool:
    """Quien gestiona activos, o alguien del equipo dueño del proyecto (aunque además tenga un área de solo lectura)."""
    alcance = usuario.acceso.alcance
    return usuario.puede("operador") or (alcance is not None and alcance.proyecto(proyecto))


def opciones(usuario) -> Dict[str, Any]:
    from app.dominios.activos import stacks

    return {
        "configured": any(cliente(p["repo"]).configurado() for p in proyectos().values()),
        "paths": [{"id": k, "label": c["label"], "description": c["description"]} for k, c in CAMINOS.items()],
        "projects": [{"id": n, "repo": p["repo"], "base": p["base"], "environment": p["environment"], "private": p["private"],
                      "paths": caminos_de(p), "tiers": list(niveles_de(p)), "services": conectables(n)}
                     for n, p in sorted(proyectos().items()) if puede_pedir(usuario, n)],
        "sizes_gb": list(TAMANOS_GB),
        "tiers": {c: {k: {x: v[x] for x in ("label", "usd", "usd_gb", "puntos") if x in v} for k, v in n.items()} for c, n in NIVELES.items()},
        "policy": {"auto_max_usd": MAX_USD, "max_usd": MAX_USD_SOLICITUD, "l_reason_min": MOTIVO_MINIMO_L, "max_open": MAX_EN_CURSO},
        "stacks": {"types": [{"id": k, "label": t["label"], "description": t["description"]} for k, t in stacks.TIPOS.items()],
                   "cost": stacks.COSTO, "budget": stacks.PRESUPUESTO, "max_ephemeral_days": stacks.MAX_EFIMERO_DIAS},
    }


def _modulo(nombre: str, fuente: str, grupos: List[List[tuple]]) -> str:
    """Bloque `module` con el formato de `terraform fmt`: los `=` alineados dentro de cada grupo."""
    lineas = [f'module "{nombre}" {{', f'  source = "{MODULOS}/{fuente}?ref={VERSION}"']
    for g in grupos:
        ancho = max(len(k) for k, _ in g)
        lineas += [""] + [f"  {k.ljust(ancho)} = {v}" for k, v in g]
    return "\n".join(lineas + ["}", ""])


def conectables(proyecto: str) -> List[str]:
    """
    A qué se conecta un complemento: servicios de este camino (`<nombre>`), stacks (`stack:<nombre>`, fase 9.4) con PR
    abierto, fusionado o activo, y las identidades que el proyecto ya tenía (adopción, `module.x.principal_id`).
    """
    adoptadas = list((proyectos().get(proyecto) or {}).get("identities") or [])
    if not db.is_configured():
        return adoptadas
    with db.session_scope() as s:
        filas = s.scalars(select(Solicitud).where(Solicitud.project == proyecto, Solicitud.status.in_(("abierto", "fusionado", "activo"))))
        nombres = {f.name if f.kind in (None, "complemento") else f"stack:{f.name}" for f in filas
                   if f.path == "servicio" or f.kind == "stack"}
    return sorted(nombres) + adoptadas


def _principal(conexion: Optional[str]) -> Optional[str]:
    """La identidad que recibe el acceso: un servicio de este camino o una referencia ya en el repo (module.x.principal_id)."""
    if not conexion:
        return None
    if REFERENCIA.fullmatch(conexion):
        return conexion
    if conexion.startswith("stack:"):
        return f"module.stack_{conexion[6:]}.identity_principal_id"
    return f"module.ca_{conexion}_identity.principal_id"


def _codigo_de_uso(camino: str, mod: str, nombre: str) -> Dict[str, Any]:
    """Cómo usar lo creado desde el código, siempre con la identidad (sin claves): salidas de Terraform y ejemplos."""
    if camino == "base-de-datos":
        return {"salidas": [f"{mod}_server"], "variables": {"DB_SERVER": f"output {mod}_server", "DB_NAME": f"sqldb-…-{nombre}"},
                "ejemplos": {
                    "Python": 'import pyodbc\ncn = pyodbc.connect("Driver={ODBC Driver 18 for SQL Server};"\n    f"Server={DB_SERVER};Database={DB_NAME};Authentication=ActiveDirectoryMsi;Encrypt=yes")',
                    "Node": "import sql from 'mssql';\nawait sql.connect({ server: process.env.DB_SERVER, database: process.env.DB_NAME,\n  authentication: { type: 'azure-active-directory-msi-app-service' }, options: { encrypt: true } });",
                    ".NET": 'var cn = new SqlConnection($"Server={dbServer};Database={dbName};Authentication=Active Directory Managed Identity;Encrypt=True");'}}
    if camino == "almacenamiento":
        return {"salidas": [f"{mod}_blob_endpoint"], "variables": {"BLOB_ENDPOINT": f"output {mod}_blob_endpoint", "CONTENEDOR": nombre},
                "ejemplos": {
                    "Python": "from azure.identity import DefaultAzureCredential\nfrom azure.storage.blob import BlobServiceClient\n"
                              "blobs = BlobServiceClient(BLOB_ENDPOINT, DefaultAzureCredential()).get_container_client(CONTENEDOR)",
                    "Node": "import { DefaultAzureCredential } from '@azure/identity';\nimport { BlobServiceClient } from '@azure/storage-blob';\n"
                            "const blobs = new BlobServiceClient(process.env.BLOB_ENDPOINT, new DefaultAzureCredential()).getContainerClient(process.env.CONTENEDOR);",
                    ".NET": "var blobs = new BlobServiceClient(new Uri(blobEndpoint), new DefaultAzureCredential()).GetBlobContainerClient(contenedor);"}}
    if camino == "cola":
        return {"salidas": [f"{mod}_queue_endpoint"], "variables": {"QUEUE_ENDPOINT": f"output {mod}_queue_endpoint", "COLA": nombre},
                "ejemplos": {
                    "Python": "from azure.identity import DefaultAzureCredential\nfrom azure.storage.queue import QueueClient\n"
                              "cola = QueueClient(QUEUE_ENDPOINT, COLA, credential=DefaultAzureCredential())\ncola.send_message('hola')",
                    "Node": "import { QueueClient } from '@azure/storage-queue';\n"
                            "const cola = new QueueClient(`${process.env.QUEUE_ENDPOINT}${process.env.COLA}`, new DefaultAzureCredential());",
                    ".NET": "var cola = new QueueClient(new Uri($\"{queueEndpoint}{cola}\"), new DefaultAzureCredential());"}}
    if camino == "secretos":
        return {"salidas": [f"{mod}_uri"], "variables": {"KEY_VAULT_URI": f"output {mod}_uri"},
                "ejemplos": {
                    "Python": "from azure.identity import DefaultAzureCredential\nfrom azure.keyvault.secrets import SecretClient\n"
                              'clave = SecretClient(KEY_VAULT_URI, DefaultAzureCredential()).get_secret("mi-secreto").value',
                    "Node": "import { SecretClient } from '@azure/keyvault-secrets';\n"
                            "const clave = (await new SecretClient(process.env.KEY_VAULT_URI, new DefaultAzureCredential()).getSecret('mi-secreto')).value;",
                    ".NET": 'var clave = new SecretClient(new Uri(keyVaultUri), new DefaultAzureCredential()).GetSecret("mi-secreto").Value.Value;'}}
    return {"salidas": [f"{mod}_url"], "variables": {"URL": f"output {mod}_url"},
            "ejemplos": {"CLI": f"az containerapp update --name <nombre de la app> --resource-group <grupo> --image <registro>/{nombre}:<versión>",
                         "Pipeline": "Publica la imagen en el registro del proyecto y actualiza la Container App con ella: la imagen de ejemplo es solo para crearla."}}


def generar(camino: str, proyecto: str, nombre: str, gb: Optional[int], numero: Optional[int], solicitante: str,
            nivel: str = "S", conexion: Optional[str] = None) -> Dict[str, Any]:
    """El archivo, su código, lo que se crea, los guardrails, el costo y cómo usarlo. No escribe en ningún lado."""
    if camino not in CAMINOS:
        raise PedidoInvalido("Ese tipo de infraestructura no existe.")
    p = proyectos().get(proyecto)
    if p is None:
        raise PedidoInvalido("Ese proyecto no tiene golden paths.")
    if not re.fullmatch(r"[a-z][a-z0-9]{2,9}", nombre):
        raise PedidoInvalido("El nombre lleva de 3 a 10 letras minúsculas o números, y empieza por letra.")
    if camino == "almacenamiento" and gb not in TAMANOS_GB:
        raise PedidoInvalido("Elige uno de los tamaños de la lista.")
    if camino not in caminos_de(p):
        raise PedidoInvalido("Ese proyecto no tiene un entorno de Container Apps configurado.")
    if nivel not in NIVELES[camino]:
        raise PedidoInvalido(f"Ese nivel no existe para {CAMINOS[camino]['label']}: {', '.join(NIVELES[camino])}.")
    if conexion and (camino == "servicio" or not (REFERENCIA.fullmatch(conexion) or CONEXION.fullmatch(conexion))):
        raise PedidoInvalido("La conexión es un servicio del proyecto, stack:<nombre> o una referencia module.<identidad>.principal_id.")
    niv = NIVELES[camino][nivel]
    prefijo = CAMINOS[camino]["prefix"]
    mod = f"{prefijo}_{nombre}"
    region = p["sql_location"] if camino == "base-de-datos" else p["location"]
    correo = solicitante if p["private"] and re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+", solicitante) else None
    principal = _principal(conexion)
    quien = (f"el stack {conexion[6:]}" if conexion and conexion.startswith("stack:") else f"el servicio {conexion}"
             if conexion and not REFERENCIA.fullmatch(conexion) else "la identidad indicada")
    partes = [
        f"# Solicitud {numero or '(sin número)'} de CloudOps Copilot: {CAMINOS[camino]['label']}, nivel {nivel}. Desde aquí es código del proyecto.\n",
        _modulo(f"{mod}_naming", "naming", [[
            ("project", f'"{proyecto}"'), ("environment", f'"{p["environment"]}"'), ("location", f'"{region}"'),
            ("instance", f'"{nombre}"'),
            # Semilla por instancia: los nombres globales se recortan y sin ella dos instancias podrían chocar.
            ("unique_seed", f'"${{data.azurerm_client_config.current.subscription_id}}-{nombre}"'),
            ("owner", f'"{correo}"' if correo else "var.owner"), ("repository", f'"{p["repo"]}"')]]),
    ]
    recursos = []
    # En un stack, el complemento va a su grupo de recursos; si no, al del proyecto (module.rg o el adoptado).
    rg = f"module.stack_{conexion[6:]}.resource_group_name" if conexion and conexion.startswith("stack:") else p.get("resource_group") or "module.rg.name"
    comun = [("resource_group_name", rg), ("location", f'"{region}"'), ("tags", f"module.{mod}_naming.tags")]
    if camino == "base-de-datos":
        if principal is None:
            partes.append("# Entra a la base sin contraseña: asígnala a la app que la use.\n" + _modulo(f"{mod}_identity", "user-assigned-identity", [[
                ("name", f'"${{module.{mod}_naming.names.user_assigned_identity}}-db"'), *comun]]))
            recursos.append({"tipo": "Identidad administrada", "detalle": "Entra a la base sin contraseña; asígnala a la app que la use"})
        partes += [
            _modulo(mod, "mssql-serverless-free", [[
                ("server_name", f"module.{mod}_naming.names.mssql_server"),
                ("database_name", f"module.{mod}_naming.names.mssql_database"), *comun], niv["args"]]).removesuffix("}\n")
            + "\n  entra_admin = {\n"
            + f'    login_username = "${{module.{mod}_naming.names.user_assigned_identity}}-db"\n'
            + f"    object_id      = {principal or f'module.{mod}_identity.principal_id'}\n  }}\n}}\n",
            f'output "{mod}_server" {{\n  description = "Servidor de la base {nombre}."\n  value       = module.{mod}.server_fqdn\n}}\n',
        ]
        recursos += [{"tipo": "Servidor Azure SQL", "detalle": f"En {region}, solo Entra ID"},
                     {"tipo": "Base de datos serverless", "detalle": f"Nivel {niv['label']}: {', '.join(niv['puntos'])}"}]
        if principal:
            recursos.append({"tipo": "Acceso", "detalle": f"{quien} entra como administrador de Entra de la base"})
    elif camino == "secretos":
        if principal is None:
            partes.append("# Lee los secretos: asígnala a la app que los use.\n" + _modulo(f"{mod}_identity", "user-assigned-identity", [[
                ("name", f'"${{module.{mod}_naming.names.user_assigned_identity}}-kv"'), *comun]]))
            recursos.append({"tipo": "Identidad administrada", "detalle": "Lee los secretos; asígnala a la app que los use"})
        partes += [
            _modulo(mod, "key-vault", [[("name", f"module.{mod}_naming.names.key_vault"), *comun,
                                        ("tenant_id", "data.azurerm_client_config.current.tenant_id")]]).removesuffix("}\n")
            + "\n  role_assignments = {\n    lector = {\n"
            + f"      principal_id         = {principal or f'module.{mod}_identity.principal_id'}\n"
            + '      role_definition_name = "Key Vault Secrets User"\n    }\n  }\n}\n',
            f'output "{mod}_uri" {{\n  description = "URI de la bóveda {nombre}."\n  value       = module.{mod}.vault_uri\n}}\n',
        ]
        recursos.append({"tipo": "Key Vault", "detalle": "RBAC, borrado suave y protección de purga"})
        recursos.append({"tipo": "Acceso", "detalle": f"{quien if principal else 'La identidad nueva'} lee los secretos (Key Vault Secrets User)"})
    elif camino == "servicio":
        partes += [
            "# La identidad del servicio: dale acceso a lo que use (base, bóveda).\n" + _modulo(f"{mod}_identity", "user-assigned-identity", [[
                ("name", f'"${{module.{mod}_naming.names.user_assigned_identity}}-ca"'), *comun]]),
            "# La imagen es de ejemplo: el pipeline del proyecto publica la suya.\n"
            + _modulo(mod, "container-app", [[
                ("name", f"module.{mod}_naming.names.container_app"), ("resource_group_name", rg),
                ("container_app_environment_id", p["container_app_environment"]),
                ("identity_ids", f"[module.{mod}_identity.id]"), ("tags", f"module.{mod}_naming.tags")], niv["args"]]).removesuffix("}\n")
            + "\n  ingress = {\n    target_port = 80\n  }\n}\n",
            f'output "{mod}_url" {{\n  description = "URL del servicio {nombre}."\n  value       = module.{mod}.url\n}}\n',
        ]
        recursos += [{"tipo": "Identidad administrada", "detalle": "La del servicio: otros pedidos del proyecto se le conectan"},
                     {"tipo": "Container App", "detalle": f"Nivel {niv['label']}: {', '.join(niv['puntos'])}; HTTPS en el puerto 80"}]
    elif camino == "cola":
        partes.append(_modulo(mod, "storage-account", [[("name", f"module.{mod}_naming.names.storage_account"), *comun,
                                                         ("queues", f'["{nombre}"]')], niv["args"]]))
        if principal:
            partes.append(f'resource "azurerm_role_assignment" "{mod}_datos" {{\n  scope                = module.{mod}.id\n'
                          f'  role_definition_name = "{ROL_DE_CONEXION[camino]}"\n  principal_id         = {principal}\n}}\n')
        partes.append(f'output "{mod}_queue_endpoint" {{\n  description = "Extremo de colas de {nombre}."\n'
                      f"  value       = module.{mod}.queue_endpoint\n}}\n")
        recursos += [{"tipo": "Cuenta de storage", "detalle": "LRS, solo Entra ID, TLS 1.2"}, {"tipo": "Cola", "detalle": nombre}]
        if principal:
            recursos.append({"tipo": "Acceso", "detalle": f"{quien} envía y lee mensajes ({ROL_DE_CONEXION[camino]})"})
    else:
        partes.append(_modulo(mod, "storage-account", [[("name", f"module.{mod}_naming.names.storage_account"), *comun,
                                                         ("containers", f'["{nombre}"]')], niv["args"]]))
        if principal:
            partes.append(f'resource "azurerm_role_assignment" "{mod}_datos" {{\n  scope                = module.{mod}.id\n'
                          f'  role_definition_name = "{ROL_DE_CONEXION[camino]}"\n  principal_id         = {principal}\n}}\n')
        partes.append(f'output "{mod}_blob_endpoint" {{\n  description = "Extremo de blobs de {nombre}."\n'
                      f"  value       = module.{mod}.primary_blob_endpoint\n}}\n")
        recursos += [{"tipo": "Cuenta de storage", "detalle": f"Nivel {niv['label']}: {', '.join(niv['puntos'])}; solo Entra ID, TLS 1.2"},
                     {"tipo": "Contenedor privado", "detalle": nombre}]
        if principal:
            recursos.append({"tipo": "Acceso", "detalle": f"{quien} lee y escribe blobs ({ROL_DE_CONEXION[camino]})"})
    costo = round(gb * niv["usd_gb"], 2) if camino == "almacenamiento" else niv["usd"]
    faltan = [t for t in ajustes.seccion("gobierno")["tags_obligatorias"] if t.lower() not in TAGS]
    guardrails = [
        {"label": "Tags obligatorias", "ok": not faltan,
         "detail": f"Faltan en el módulo: {', '.join(faltan)}" if faltan else "Todas, desde el módulo naming"},
        {"label": "Región y entorno del proyecto", "ok": True, "detail": f"{region}, {p['environment']}"},
        {"label": "Módulos en versión fija", "ok": True, "detail": f"terraform-modules-iac {VERSION}"},
        {"label": "Sin claves ni acceso anónimo", "ok": True, "detail": "Solo Entra ID y TLS 1.2"},
        {"label": "Costo", "ok": costo <= MAX_USD_SOLICITUD, "detail": f"≈ {costo:.2f} USD al mes (tope por solicitud {MAX_USD_SOLICITUD:.0f})"},
    ]
    permitidos = niveles_de(p) if camino not in ("secretos", "cola") else ("S",)
    guardrails.append({"label": f"Nivel permitido en {p['environment']}", "ok": nivel in permitidos,
                       "detail": f"{nivel}: {niv['label']}" if nivel in permitidos else f"En {p['environment']} se piden {', '.join(permitidos)}"})
    if conexion and not REFERENCIA.fullmatch(conexion):
        existe = conexion in conectables(proyecto)
        guardrails.append({"label": "Conexión", "ok": existe,
                           "detail": f"{conexion} existe en {proyecto}" if existe
                           else f"No hay un servicio o stack {conexion} pedido en {proyecto} (PR abierto, fusionado o activo)"})
    if camino == "servicio":
        largo = len(f"ca-{proyecto}-{p['environment']}-{REGION.get(region, region)}-{nombre}")
        guardrails.append({"label": "Nombre de la Container App", "ok": largo <= 32, "detail": f"{largo} de 32 caracteres"})
    return {"file": f"{CARPETA}/gp_{mod}.tf", "code": "\n".join(partes), "guardrails": guardrails,
            "ok": all(g["ok"] for g in guardrails), "cost_usd": costo, "repo": p["repo"], "base": p["base"],
            "owner": correo or "el responsable del proyecto", "tier": nivel, "resources": recursos,
            "usage": _codigo_de_uso(camino, mod, nombre)}


def _publica(f: Solicitud) -> Dict[str, Any]:
    return {"id": f.id, "kind": f.kind or "complemento", "path": f.path, "project": f.project, "name": f.name, "size_gb": f.size_gb,
            "reason": f.reason, "status": f.status, "requested_by": f.requested_by, "created_at": f.created_at.isoformat(),
            "updated_at": f.updated_at.isoformat() if f.updated_at else None, "repo": f.repo, "pr_number": f.pr_number,
            "pr_url": f.pr_url, "cost_usd": f.cost_usd, "error": f.error, "check_ok": f.check_ok, "check_detail": f.check_detail,
            "decided_by": f.decided_by, "auto_approved": bool(f.auto_approved),
            "tier": f.tier or ("S" if f.path in CAMINOS else None), "connection": f.connection,
            "manifest": json.loads(f.manifest) if f.manifest else None, "parent_id": f.parent_id,
            "expires_on": f.expires_on.isoformat() if f.expires_on else None, "file_path": f.file_path,
            "verified_at": _utc(f.verified_at).isoformat() if f.verified_at else None, "real_cost_usd": f.real_cost_usd}


TITULO = {"complemento": "feat(infra): {etiqueta}", "stack": "feat(infra): stack {path} {name}",
          "cambio": "chore(infra): cambio en el stack {name}", "baja": "chore(infra): baja del stack {name}"}


def abrir(id_: int) -> Dict[str, Any]:
    """
    Abre el PR de una solicitud aprobada (complemento, stack, cambio o baja): agrega, reemplaza o quita su archivo.
    Un fallo de GitHub o Azure DevOps queda en la solicitud.
    """
    with db.session_scope() as s:
        fila = s.get(Solicitud, id_)
        kind, proyecto, nombre, path = fila.kind or "complemento", fila.project, fila.name, fila.path
        g = de_solicitud(fila)
        fila.status, fila.error, fila.updated_at = "creando", None, datetime.now(timezone.utc)
    p = proyectos()[proyecto]
    etiqueta = f"{CAMINOS[path]['label']} {nombre}" if kind == "complemento" else nombre
    prefijo = CAMINOS[path]["prefix"] if kind == "complemento" else kind
    try:
        numero, url, sha = cliente(p["repo"]).abrir_pr(
            p["repo"], p["base"], f"{p['branch_prefix']}golden-path-{id_}-{prefijo}-{nombre}", g["file"], g["code"] or "",
            TITULO[kind].format(etiqueta=etiqueta, path=path, name=nombre), _cuerpo(id_, kind, path, g), exige_privado=p["private"],
            modo=g["modo"])
        cambios: Dict[str, Any] = {"status": "abierto", "pr_number": numero, "pr_url": url}
        # El código es el generado: el check sale verde; si alguien lo edita, `actualizar` lo revisa de nuevo.
        if sha and _publicar_check(p["repo"], sha, True, "Código generado por la plataforma: cumple los guardrails"):
            cambios.update(checked_sha=sha, check_ok=True)
    except github_app.ErrorGitHub as exc:
        cambios = {"status": "error", "error": str(exc)[:500]}
    with db.session_scope() as s:
        fila = s.get(Solicitud, id_)
        for k, v in cambios.items():
            setattr(fila, k, v)
        fila.updated_at = datetime.now(timezone.utc)
        s.flush()
        return _publica(fila)


def _cuerpo(id_: int, kind: str, path: str, g: Dict[str, Any]) -> str:
    if kind == "baja":
        return (f"Solicitud {id_} de CloudOps Copilot: baja de un stack. Al fusionar, el pipeline de este repositorio destruye "
                "sus recursos. Quién la pidió y por qué está en *Activos → Pedir infraestructura*.")
    que = CAMINOS[path]["description"] if kind == "complemento" else f"Stack {path}, tier {g['manifest']['tier']}."
    filas = "\n".join(f"| {x['label']} | {x['detail']} |" for x in g["guardrails"])
    return (f"Solicitud {id_} de CloudOps Copilot ({kind}). Quién la pidió y por qué está en *Activos → Pedir infraestructura*."
            f"\n\n{que}\n\n| Guardrail | Resultado |\n|---|---|\n{filas}\n\n"
            "El plan lo calcula el pipeline de este repositorio. La plataforma no fusiona ni aplica: lo hace quien revisa.")


def listar(alcance=None) -> List[Dict[str, Any]]:
    with db.session_scope() as s:
        filas = list(s.scalars(select(Solicitud).order_by(Solicitud.created_at.desc(), Solicitud.id.desc()).limit(200)))
        return [_publica(f) for f in filas if alcance is None or alcance.proyecto(f.project)]


def _publicar_check(repo: str, sha: str, ok: bool, detalle: str) -> bool:
    try:
        cliente(repo).publicar_estado(repo, sha, ok, detalle, f"{config.FRONTEND_URL}/#/activos/pedir")
        return True
    except github_app.ErrorGitHub as exc:
        # Sin el permiso "Commit statuses" en la App, el PR sigue: solo falta el check.
        print(f"[golden-paths] No se pudo publicar el check en {repo}@{sha[:7]}: {exc}")
        return False


def revisar_codigo(codigo: str, p: Dict[str, Any]) -> List[str]:
    """Lo que no cumple en un archivo editado. Vacío = cumple."""
    problemas = []
    if re.search(r"^\s*(provider|terraform|data)\s", codigo, re.M) or re.search(r'^\s*resource\s+"(?!azurerm_role_assignment")', codigo, re.M):
        problemas.append("solo módulos, salidas y asignaciones de rol: nada de otros resource, data, provider ni terraform")
    for rol in re.findall(r'^\s*role_definition_name\s*=\s*"([^"]*)"', codigo, re.M):
        if rol not in ROLES_PERMITIDOS:
            problemas.append(f"rol no permitido: {rol} (solo {', '.join(sorted(ROLES_PERMITIDOS))})")
    fuente = re.escape(MODULOS) + r"/[a-z0-9-]+\?ref=v\d+\.\d+\.\d+"
    if any(not re.fullmatch(fuente, f) for f in re.findall(r'^\s*source\s*=\s*"([^"]*)"', codigo, re.M)):
        problemas.append("módulos solo de terraform-modules-iac y en una versión fija")
    for nombre, cuerpo in re.findall(r'^module\s+"([^"]+)"\s*\{(.*?)^\}', codigo, re.M | re.S):
        if not nombre.endswith("_naming") and not re.search(r"^\s*tags\s*=\s*module\.[a-z0-9_]+_naming\.tags\s*$", cuerpo, re.M):
            problemas.append(f"{nombre}: las tags tienen que salir del módulo naming")
    if re.search(r"(shared_access_key_enabled|allow_insecure)\s*=\s*true|purge_protection_enabled\s*=\s*false", codigo):
        problemas.append("claves compartidas, tráfico inseguro o bóveda sin protección de purga")
    regiones = {p["location"], p["sql_location"]}
    fuera = sorted(set(re.findall(r'^\s*location\s*=\s*"([^"]*)"', codigo, re.M)) - regiones)
    if fuera:
        problemas.append(f"región fuera de las del proyecto: {', '.join(fuera)}")
    return problemas


def evaluar(f: Solicitud, codigo: Optional[str], hoy=None) -> Tuple[bool, str]:
    """El resultado del check para el archivo como quedó en la cabeza del PR."""
    p = proyectos().get(f.project)
    if p is None:
        return False, "El proyecto ya no tiene golden paths"
    kind = f.kind or "complemento"
    if kind == "especial":  # fase 9.6: fuera de catálogo, vale mientras la excepción esté vigente
        hoy = hoy or datetime.now(timezone.utc).date()
        if f.expires_on and hoy <= f.expires_on:
            return True, f"Fuera de catálogo: excepción #{f.id} vigente hasta {f.expires_on.isoformat()}"
        return False, f"Fuera de catálogo: la excepción #{f.id} venció" + (f" el {f.expires_on.isoformat()}" if f.expires_on else "")
    if kind == "baja":
        return (True, "Baja generada por la plataforma") if codigo is None else (False, "La baja tiene que quitar el archivo del stack")
    if codigo is None:
        return False, "Se borró el archivo del golden path"
    if codigo == de_solicitud(f)["code"]:
        return True, "Código generado por la plataforma: cumple los guardrails"
    if kind in ("stack", "cambio"):
        return False, "Los valores del stack salen del manifiesto aprobado: pide un cambio en el panel en vez de editarlo"
    problemas = revisar_codigo(codigo, p)
    return (False, "No cumple: " + "; ".join(problemas)) if problemas else (True, "Editado y cumple los guardrails")


def actualizar(ahora: Optional[datetime] = None) -> None:
    """
    Consulta en GitHub los PR abiertos que no se miran hace 2 minutos (5 por vez, para no demorar la página): su estado y,
    si la cabeza cambió, vuelve a correr los guardrails sobre el archivo y publica el check.
    shortcut: sin webhook, un commit nuevo se revisa al abrir *Pedir infraestructura*; con webhook sería al instante.
    """
    ahora = ahora or datetime.now(timezone.utc)
    with db.session_scope() as s:
        ids = [f.id for f in s.scalars(select(Solicitud).where(
            Solicitud.status == "abierto", Solicitud.updated_at < ahora - timedelta(minutes=2)).order_by(Solicitud.updated_at).limit(5))]
    for id_ in ids:
        with db.session_scope() as s:
            f = s.get(Solicitud, id_)
            s.expunge(f)
        archivo = (de_solicitud(f)["file"] if f.project in proyectos() else "") or ""
        if not cliente(f.repo).configurado():
            continue
        try:
            estado, sha, codigo = cliente(f.repo).revisar_pr(f.repo, f.pr_number, archivo)
        except (github_app.ErrorGitHub, PedidoInvalido) as exc:
            print(f"[golden-paths] No se pudo consultar {f.repo}#{f.pr_number}: {exc}")
            continue
        cambios: Dict[str, Any] = {"status": estado, "updated_at": ahora}
        if estado == "abierto" and sha and sha != f.checked_sha:
            ok, detalle = evaluar(f, codigo)
            if _publicar_check(f.repo, sha, ok, detalle):
                cambios.update(checked_sha=sha, check_ok=ok, check_detail=detalle[:300])
        with db.session_scope() as s:
            fila = s.get(Solicitud, id_)
            for k, v in cambios.items():
                setattr(fila, k, v)
