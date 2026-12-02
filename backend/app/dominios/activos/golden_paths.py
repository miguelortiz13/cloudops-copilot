"""
Golden paths (fase 8.3, plan 13): pedir infraestructura desde el panel y recibirla como PR de Terraform en el
repositorio del proyecto, con los módulos de terraform-modules-iac en una versión fija.

- El código sale de plantillas: lo único que escribe quien pide es un nombre corto y opciones de una lista.
- Repositorio, rama, entorno y región de cada proyecto los fija plataforma (`GOLDEN_PATHS`, Terraform).
- Se apoya en la estructura estándar de un proyecto: `module.rg`, `var.owner` y `data.azurerm_client_config.current`.
- Un repositorio público no recibe correos ni el motivo del pedido: el PR lleva el número de solicitud.
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core import ajustes
from app.db import engine as db
from app.db.models import GoldenPathRequest as Solicitud
from app.services import github_app

MODULOS = "git::https://github.com/miguelortiz13/terraform-modules-iac.git//modules/azure"
VERSION = "v0.4.0"
CARPETA = "infra/terraform"
# Las que pone el módulo `naming` en todo lo que crea.
TAGS = {"project", "environment", "owner", "repository", "costcenter", "managedby"}
MAX_EN_CURSO = 3
# shortcut: precio de lista aproximado de blob Hot LRS; consultar la API de precios si se suman SKUs.
USD_POR_GB = 0.02
TAMANOS_GB = (1, 10, 50, 100)
MAX_USD = 5.0

CAMINOS: Dict[str, Dict[str, str]] = {
    "base-de-datos": {"label": "Base de datos SQL", "prefix": "db",
                      "description": "Azure SQL serverless con la oferta gratuita, sin contraseñas: entra una identidad administrada. "
                                     "Al agotar el cupo del mes se pausa, no factura."},
    "almacenamiento": {"label": "Almacenamiento de archivos", "prefix": "st",
                       "description": "Storage con un contenedor privado, solo Entra ID (sin claves), TLS 1.2 y papelera de 7 días."},
}


class PedidoInvalido(ValueError):
    pass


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
        and re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", str(p.get("repo", "")))
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,60}", str(p.get("base") or "main"))
        and re.fullmatch(r"[A-Za-z0-9/-]{0,30}", str(p.get("branch_prefix") if p.get("branch_prefix") is not None else "feature/"))
        and (p.get("environment") or "prod") in ("dev", "qa", "prod", "lab")
        and all(re.fullmatch(r"[a-z0-9]{3,30}", str(x)) for x in (p.get("location", ""), p.get("sql_location") or p.get("location", "")))
        and isinstance(p.get("private", False), bool))


def puede_pedir(usuario, proyecto: str) -> bool:
    """Quien gestiona activos, o alguien del equipo dueño del proyecto (aunque además tenga un área de solo lectura)."""
    alcance = usuario.acceso.alcance
    return usuario.puede("operador") or (alcance is not None and alcance.proyecto(proyecto))


def opciones(usuario) -> Dict[str, Any]:
    return {
        "configured": github_app.configurado() and bool(proyectos()),
        "paths": [{"id": k, "label": c["label"], "description": c["description"]} for k, c in CAMINOS.items()],
        "projects": [{"id": n, "repo": p["repo"], "base": p["base"], "environment": p["environment"], "private": p["private"]}
                     for n, p in sorted(proyectos().items()) if puede_pedir(usuario, n)],
        "sizes_gb": list(TAMANOS_GB),
    }


def _modulo(nombre: str, fuente: str, grupos: List[List[tuple]]) -> str:
    """Bloque `module` con el formato de `terraform fmt`: los `=` alineados dentro de cada grupo."""
    lineas = [f'module "{nombre}" {{', f'  source = "{MODULOS}/{fuente}?ref={VERSION}"']
    for g in grupos:
        ancho = max(len(k) for k, _ in g)
        lineas += [""] + [f"  {k.ljust(ancho)} = {v}" for k, v in g]
    return "\n".join(lineas + ["}", ""])


def generar(camino: str, proyecto: str, nombre: str, gb: Optional[int], numero: Optional[int], solicitante: str) -> Dict[str, Any]:
    """El archivo, su código, los guardrails y el costo estimado. No escribe en ningún lado."""
    if camino not in CAMINOS:
        raise PedidoInvalido("Ese tipo de infraestructura no existe.")
    p = proyectos().get(proyecto)
    if p is None:
        raise PedidoInvalido("Ese proyecto no tiene golden paths.")
    if not re.fullmatch(r"[a-z][a-z0-9]{2,9}", nombre):
        raise PedidoInvalido("El nombre lleva de 3 a 10 letras minúsculas o números, y empieza por letra.")
    if camino == "almacenamiento" and gb not in TAMANOS_GB:
        raise PedidoInvalido("Elige uno de los tamaños de la lista.")
    prefijo = CAMINOS[camino]["prefix"]
    mod = f"{prefijo}_{nombre}"
    region = p["sql_location"] if camino == "base-de-datos" else p["location"]
    correo = solicitante if p["private"] and re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+", solicitante) else None
    partes = [
        f"# Solicitud {numero or '(sin número)'} de CloudOps Copilot: {CAMINOS[camino]['label']}. Desde aquí es código del proyecto.\n",
        _modulo(f"{mod}_naming", "naming", [[
            ("project", f'"{proyecto}"'), ("environment", f'"{p["environment"]}"'), ("location", f'"{region}"'),
            ("instance", f'"{nombre}"'),
            # Semilla por instancia: los nombres globales se recortan y sin ella dos instancias podrían chocar.
            ("unique_seed", f'"${{data.azurerm_client_config.current.subscription_id}}-{nombre}"'),
            ("owner", f'"{correo}"' if correo else "var.owner"), ("repository", f'"{p["repo"]}"')]]),
    ]
    comun = [("resource_group_name", "module.rg.name"), ("location", f'"{region}"'), ("tags", f"module.{mod}_naming.tags")]
    if camino == "base-de-datos":
        partes += [
            "# Entra a la base sin contraseña: asígnala a la app que la use.\n" + _modulo(f"{mod}_identity", "user-assigned-identity", [[
                ("name", f'"${{module.{mod}_naming.names.user_assigned_identity}}-db"'), *comun]]),
            _modulo(mod, "mssql-serverless-free", [[
                ("server_name", f"module.{mod}_naming.names.mssql_server"),
                ("database_name", f"module.{mod}_naming.names.mssql_database"), *comun]]).removesuffix("}\n")
            + "\n  entra_admin = {\n"
            + f'    login_username = "${{module.{mod}_naming.names.user_assigned_identity}}-db"\n'
            + f"    object_id      = module.{mod}_identity.principal_id\n  }}\n}}\n",
            f'output "{mod}_server" {{\n  description = "Servidor de la base {nombre}."\n  value       = module.{mod}.server_fqdn\n}}\n',
        ]
        costo = 0.0
    else:
        partes += [
            _modulo(mod, "storage-account", [[("name", f"module.{mod}_naming.names.storage_account"), *comun,
                                              ("containers", f'["{nombre}"]')]]),
            f'output "{mod}_blob_endpoint" {{\n  description = "Extremo de blobs de {nombre}."\n'
            f"  value       = module.{mod}.primary_blob_endpoint\n}}\n",
        ]
        costo = round(gb * USD_POR_GB, 2)
    faltan = [t for t in ajustes.seccion("gobierno")["tags_obligatorias"] if t.lower() not in TAGS]
    guardrails = [
        {"label": "Tags obligatorias", "ok": not faltan,
         "detail": f"Faltan en el módulo: {', '.join(faltan)}" if faltan else "Todas, desde el módulo naming"},
        {"label": "Región y entorno del proyecto", "ok": True, "detail": f"{region}, {p['environment']}"},
        {"label": "Módulos en versión fija", "ok": True, "detail": f"terraform-modules-iac {VERSION}"},
        {"label": "Sin claves ni acceso anónimo", "ok": True, "detail": "Solo Entra ID y TLS 1.2"},
        {"label": "Costo", "ok": costo <= MAX_USD, "detail": f"≈ {costo:.2f} USD al mes (tope {MAX_USD:.0f})"},
    ]
    return {"file": f"{CARPETA}/gp_{mod}.tf", "code": "\n".join(partes), "guardrails": guardrails,
            "ok": all(g["ok"] for g in guardrails), "cost_usd": costo, "repo": p["repo"], "base": p["base"],
            "owner": correo or "el responsable del proyecto"}


def _publica(f: Solicitud) -> Dict[str, Any]:
    return {"id": f.id, "path": f.path, "project": f.project, "name": f.name, "reason": f.reason, "status": f.status,
            "requested_by": f.requested_by, "created_at": f.created_at.isoformat(), "repo": f.repo, "pr_number": f.pr_number,
            "pr_url": f.pr_url, "cost_usd": f.cost_usd, "error": f.error}


def pedir(usuario, camino: str, proyecto: str, nombre: str, gb: Optional[int], motivo: str) -> Dict[str, Any]:
    """Valida, registra la solicitud y abre el PR. La solicitud queda registrada aunque GitHub falle."""
    previa = generar(camino, proyecto, nombre, gb, None, usuario.actor)
    if not previa["ok"]:
        raise PedidoInvalido("No cumple: " + "; ".join(f"{x['label']} ({x['detail']})" for x in previa["guardrails"] if not x["ok"]))
    p, ahora = proyectos()[proyecto], datetime.now(timezone.utc)
    with db.session_scope() as s:
        # Lo que quedó "creando" (el proceso murió a medias) deja de contar a los 10 minutos.
        vivas = select(Solicitud).where(Solicitud.project == proyecto, (Solicitud.status == "abierto") | (
            (Solicitud.status == "creando") & (Solicitud.created_at > ahora - timedelta(minutes=10))))
        abiertas = list(s.scalars(vivas))
        if any(x.path == camino and x.name == nombre for x in abiertas):
            raise PedidoInvalido("Ya hay una solicitud en curso con ese nombre.")
        if len(abiertas) >= MAX_EN_CURSO:
            raise PedidoInvalido(f"El proyecto ya tiene {MAX_EN_CURSO} solicitudes en curso: revisa esos PR primero.")
        fila = Solicitud(path=camino, project=proyecto, name=nombre, size_gb=gb if camino == "almacenamiento" else None, reason=motivo,
                         status="creando", requested_by=usuario.actor, repo=p["repo"], created_at=ahora, updated_at=ahora, cost_usd=previa["cost_usd"])
        s.add(fila)
        s.flush()
        id_ = fila.id
    g = generar(camino, proyecto, nombre, gb, id_, usuario.actor)
    try:
        titulo = f"feat(infra): {CAMINOS[camino]['label']} {nombre}"
        numero, url = github_app.abrir_pr(
            p["repo"], p["base"], f"{p['branch_prefix']}golden-path-{id_}-{CAMINOS[camino]['prefix']}-{nombre}", g["file"], g["code"],
            titulo, _cuerpo(id_, camino, g), exige_privado=p["private"])
        cambios: Dict[str, Any] = {"status": "abierto", "pr_number": numero, "pr_url": url}
    except github_app.ErrorGitHub as exc:
        cambios = {"status": "error", "error": str(exc)[:500]}
    with db.session_scope() as s:
        fila = s.get(Solicitud, id_)
        for k, v in cambios.items():
            setattr(fila, k, v)
        fila.updated_at = datetime.now(timezone.utc)
        s.flush()
        return _publica(fila)


def _cuerpo(id_: int, camino: str, g: Dict[str, Any]) -> str:
    filas = "\n".join(f"| {x['label']} | {x['detail']} |" for x in g["guardrails"])
    return (f"Solicitud {id_} de CloudOps Copilot: {CAMINOS[camino]['label']}. Quién la pidió y por qué está en "
            f"*Activos → Pedir infraestructura*.\n\n{CAMINOS[camino]['description']}\n\n| Guardrail | Resultado |\n|---|---|\n{filas}\n\n"
            "El plan lo calcula el pipeline de este repositorio. La plataforma no fusiona ni aplica: lo hace quien revisa.")


def listar(alcance=None) -> List[Dict[str, Any]]:
    with db.session_scope() as s:
        filas = list(s.scalars(select(Solicitud).order_by(Solicitud.created_at.desc(), Solicitud.id.desc()).limit(200)))
        return [_publica(f) for f in filas if alcance is None or alcance.proyecto(f.project)]


def actualizar(ahora: Optional[datetime] = None) -> None:
    """Consulta en GitHub los PR abiertos que no se miran hace 2 minutos (5 por vez, para no demorar la página)."""
    ahora = ahora or datetime.now(timezone.utc)
    if not github_app.configurado():
        return
    with db.session_scope() as s:
        filas = [(f.id, f.repo, f.pr_number) for f in s.scalars(select(Solicitud).where(
            Solicitud.status == "abierto", Solicitud.updated_at < ahora - timedelta(minutes=2)).order_by(Solicitud.updated_at).limit(5))]
    for id_, repo, numero in filas:
        try:
            estado = github_app.estado_pr(repo, numero)
        except github_app.ErrorGitHub as exc:
            print(f"[golden-paths] No se pudo consultar {repo}#{numero}: {exc}")
            continue
        with db.session_scope() as s:
            f = s.get(Solicitud, id_)
            f.status, f.updated_at = estado, ahora

