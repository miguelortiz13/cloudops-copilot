"""
Azure Repos para los golden paths y las solicitudes (plan 15, A6): la misma interfaz que app/services/github_app.py.

Se autentica con la **identidad administrada** del API (Entra ID, sin PAT): hay que agregarla como usuario de la
organización de Azure DevOps (Basic) con permiso *Contribute* y *Create branch* en el repositorio, y *Contribute to pull
requests*. Nunca fusiona: la revisión, la política de rama y el apply son del proyecto. Repositorio: `org/proyecto/repo`.

El check `cloudops/guardrails` va como estado del commit (Git commit statuses): una política de rama puede exigirlo.
"""

import base64
import os
from typing import Any, Optional, Tuple
from urllib.parse import quote

import requests

from app.services.github_app import ErrorGitHub

RECURSO = "499b84ac-1321-427f-aa17-267ca6975798/.default"  # Azure DevOps en Entra ID
VERSION = "7.1"
CERO = "0" * 40


class ErrorAzureDevOps(ErrorGitHub):
    """Misma familia que el error de GitHub: golden_paths los maneja igual."""


def configurado() -> bool:
    """Con identidad administrada (en Azure) o la sesión de desarrollo, siempre se puede intentar; un fallo queda en la solicitud."""
    return True


def _token() -> str:
    from azure.identity import DefaultAzureCredential

    try:
        return DefaultAzureCredential(managed_identity_client_id=os.getenv("AZURE_MANAGED_IDENTITY_CLIENT_ID") or None).get_token(RECURSO).token
    except Exception as exc:  # noqa: BLE001
        raise ErrorAzureDevOps(f"No se pudo obtener un token de Azure DevOps para la identidad: {type(exc).__name__}") from exc


def _partes(repo: str) -> Tuple[str, str, str]:
    org, proyecto, nombre = repo.split("/", 2)
    return org, proyecto, nombre


def _pedir(metodo: str, url: str, token: str, cuerpo: Any = None, texto: bool = False) -> Any:
    try:
        r = requests.request(metodo, url, json=cuerpo, timeout=30,
                             headers={"Authorization": f"Bearer {token}", "Accept": "text/plain" if texto else "application/json"})
    except requests.RequestException as exc:
        raise ErrorAzureDevOps(f"Azure DevOps no respondió: {type(exc).__name__}") from exc
    if r.status_code >= 300 or (not texto and "html" in r.headers.get("content-type", "")):
        # Sin permisos, Azure DevOps a veces redirige al login (HTML) en lugar de responder 401.
        mensaje = ""
        try:
            mensaje = r.json().get("message", "")
        except ValueError:
            pass
        raise ErrorAzureDevOps(f"Azure DevOps respondió {r.status_code}: {mensaje[:200] or 'sin permiso o sin acceso'}", r.status_code)
    return r.text if texto else (r.json() if r.content else None)


def _git(repo: str, ruta: str) -> str:
    org, proyecto, nombre = _partes(repo)
    return f"https://dev.azure.com/{quote(org)}/{quote(proyecto)}/_apis/git/repositories/{quote(nombre)}{ruta}"


def abrir_pr(repo: str, base: str, rama: str, ruta: str, contenido: str, titulo: str, cuerpo: str,
             exige_privado: bool = False, modo: str = "crear") -> Tuple[int, str, str]:
    """Un PR que agrega (`crear`), reemplaza (`cambiar`) o quita (`borrar`) un archivo, como el de GitHub."""
    token = _token()
    org, proyecto, nombre = _partes(repo)
    v = f"api-version={VERSION}"
    if exige_privado:
        visible = _pedir("GET", f"https://dev.azure.com/{quote(org)}/_apis/projects/{quote(proyecto)}?{v}", token).get("visibility")
        if str(visible).lower() != "private":
            raise ErrorAzureDevOps(f"{repo} está declarado privado y su proyecto no lo es: no se escribe nada en él.")
    try:
        _pedir("GET", _git(repo, f"/items?path={quote('/' + ruta)}&versionDescriptor.version={quote(base)}"
                                 f"&versionDescriptor.versionType=branch&{v}"), token)
        existe = True
    except ErrorAzureDevOps as exc:
        if exc.estado != 404:
            raise
        existe = False
    if modo == "crear" and existe:
        raise ErrorAzureDevOps(f"Ya existe {ruta} en {base}: elige otro nombre.", 422)
    if modo != "crear" and not existe:
        raise ErrorAzureDevOps(f"No existe {ruta} en {base}: no hay nada que cambiar.", 404)
    refs = _pedir("GET", _git(repo, f"/refs?filter={quote('heads/' + base)}&{v}"), token).get("value") or []
    padre = next((r["objectId"] for r in refs if r["name"] == f"refs/heads/{base}"), None)
    if padre is None:
        raise ErrorAzureDevOps(f"No existe la rama {base} en {repo}.", 404)
    empuje = _pedir("POST", _git(repo, f"/pushes?{v}"), token, {
        "refUpdates": [{"name": f"refs/heads/{rama}", "oldObjectId": CERO}],
        "commits": [{"comment": titulo, "parents": [padre], "changes": [
            {"changeType": "delete", "item": {"path": "/" + ruta}} if modo == "borrar" else {
                "changeType": "edit" if modo == "cambiar" else "add", "item": {"path": "/" + ruta},
                "newContent": {"content": base64.b64encode(contenido.encode()).decode(), "contentType": "base64encoded"}}]}]})
    sha = empuje["commits"][0]["commitId"]
    try:
        pr = _pedir("POST", _git(repo, f"/pullrequests?{v}"), token, {
            "sourceRefName": f"refs/heads/{rama}", "targetRefName": f"refs/heads/{base}", "title": titulo, "description": cuerpo[:4000]})
    except ErrorAzureDevOps:
        try:
            _pedir("POST", _git(repo, f"/refs?{v}"), token, [{"name": f"refs/heads/{rama}", "oldObjectId": sha, "newObjectId": CERO}])
        except ErrorAzureDevOps as exc:
            print(f"[azure-devops] No se pudo borrar la rama {rama} de {repo}: {exc}")
        raise
    numero = int(pr["pullRequestId"])
    return numero, f"https://dev.azure.com/{quote(org)}/{quote(proyecto)}/_git/{quote(nombre)}/pullrequest/{numero}", sha


def revisar_pr(repo: str, numero: int, ruta: str) -> Tuple[str, str, Optional[str]]:
    """(estado, sha de la cabeza, contenido del archivo en la cabeza o None si se borró)."""
    token = _token()
    v = f"api-version={VERSION}"
    pr = _pedir("GET", _git(repo, f"/pullrequests/{int(numero)}?{v}"), token)
    estado = {"completed": "fusionado", "abandoned": "cerrado"}.get(pr.get("status"), "abierto")
    sha = str((pr.get("lastMergeSourceCommit") or {}).get("commitId", ""))
    if estado != "abierto" or not sha:
        return estado, sha, None
    try:
        contenido = _pedir("GET", _git(repo, f"/items?path={quote('/' + ruta)}&versionDescriptor.version={sha}"
                                             f"&versionDescriptor.versionType=commit&{v}"), token, texto=True)
    except ErrorAzureDevOps as exc:
        if exc.estado == 404:
            return estado, sha, None
        raise
    return estado, sha, contenido


def publicar_estado(repo: str, sha: str, ok: bool, descripcion: str, enlace: str) -> None:
    """El estado `cloudops/guardrails` del commit; una política de rama puede exigirlo."""
    _pedir("POST", _git(repo, f"/commits/{sha}/statuses?api-version={VERSION}"), _token(), {
        "state": "succeeded" if ok else "failed", "description": descripcion[:140], "targetUrl": enlace,
        "context": {"genre": "cloudops", "name": "guardrails"}})

