"""
GitHub App de los golden paths (fase 8.3): abre PRs en el repositorio de cada proyecto.

La App se instala solo en los repositorios elegidos, con permiso de contenido y PRs (no de workflows ni de
administración). Cada operación pide un token de instalación limitado a un repositorio, que vence en una hora. Nunca
fusiona: la revisión y el apply son del proyecto.
"""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

import jwt

API = "https://api.github.com"


class ErrorGitHub(RuntimeError):
    def __init__(self, mensaje: str, estado: int = 0):
        super().__init__(mensaje)
        self.estado = estado


def configurado() -> bool:
    return bool(os.getenv("GITHUB_APP_ID", "").strip() and os.getenv("GITHUB_APP_PRIVATE_KEY", "").strip())


def _pedir(metodo: str, ruta: str, token: str, cuerpo: Optional[Dict[str, Any]] = None) -> Any:
    peticion = urllib.request.Request(
        API + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cloudops-copilot"})
    try:
        with urllib.request.urlopen(peticion, timeout=20) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as exc:
        try:
            mensaje = json.loads(exc.read()).get("message", "")
        except ValueError:
            mensaje = ""
        raise ErrorGitHub(f"GitHub respondió {exc.code}: {mensaje[:200]}", exc.code) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ErrorGitHub(f"GitHub no respondió: {type(exc).__name__}") from exc


ESCRIBIR = {"contents": "write", "pull_requests": "write"}
CONTEXTO = "cloudops/guardrails"


def _token(repo: str, permisos: Optional[Dict[str, str]] = None) -> str:
    """Token de instalación para un solo repositorio, con los permisos justos."""
    ahora = int(time.time())
    # La clave puede llegar con los saltos de línea escapados (variable de entorno de una línea).
    clave = os.environ["GITHUB_APP_PRIVATE_KEY"].replace("\\n", "\n")
    try:
        firma = jwt.encode({"iat": ahora - 60, "exp": ahora + 540, "iss": os.environ["GITHUB_APP_ID"].strip()}, clave, algorithm="RS256")
    except Exception as exc:
        raise ErrorGitHub("La clave de la GitHub App no es válida.") from exc
    try:
        instalacion = _pedir("GET", f"/repos/{repo}/installation", firma)["id"]
    except ErrorGitHub as exc:
        if exc.estado == 404:
            raise ErrorGitHub(f"La GitHub App no está instalada en {repo}.", 404) from exc
        raise
    return _pedir("POST", f"/app/installations/{instalacion}/access_tokens", firma, {
        "repositories": [repo.split("/", 1)[1]], "permissions": permisos or ESCRIBIR})["token"]


def abrir_pr(repo: str, base: str, rama: str, ruta: str, contenido: str, titulo: str, cuerpo: str,
             exige_privado: bool = False, modo: str = "crear") -> Tuple[int, str, str]:
    """
    Un PR que agrega (`crear`), reemplaza (`cambiar`) o quita (`borrar`) un archivo. Devuelve (número, url, sha del
    commit). Si algo falla después de crear la rama, la borra.
    """
    token = _token(repo)
    if exige_privado and _pedir("GET", f"/repos/{repo}", token).get("private") is not True:
        raise ErrorGitHub(f"{repo} está declarado privado y no lo es: no se escribe nada en él.")
    archivo = urllib.parse.quote(ruta)
    try:
        previo = _pedir("GET", f"/repos/{repo}/contents/{archivo}?ref={urllib.parse.quote(base, safe='')}", token)
    except ErrorGitHub as exc:
        if exc.estado != 404:
            raise
        previo = None
    if modo == "crear" and previo is not None:
        raise ErrorGitHub(f"Ya existe {ruta} en {base}: elige otro nombre.", 422)
    if modo != "crear" and previo is None:
        raise ErrorGitHub(f"No existe {ruta} en {base}: no hay nada que cambiar.", 404)
    sha = _pedir("GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(base)}", token)["object"]["sha"]
    _pedir("POST", f"/repos/{repo}/git/refs", token, {"ref": f"refs/heads/{rama}", "sha": sha})
    try:
        if modo == "borrar":
            commit = _pedir("DELETE", f"/repos/{repo}/contents/{archivo}", token, {"message": titulo, "sha": previo["sha"], "branch": rama})
        else:
            commit = _pedir("PUT", f"/repos/{repo}/contents/{archivo}", token, {
                "message": titulo, "content": base64.b64encode(contenido.encode()).decode(), "branch": rama,
                **({"sha": previo["sha"]} if previo else {})})
        pr = _pedir("POST", f"/repos/{repo}/pulls", token, {"title": titulo, "head": rama, "base": base, "body": cuerpo})
    except ErrorGitHub:
        try:
            _pedir("DELETE", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(rama)}", token)
        except ErrorGitHub as exc:
            print(f"[github] No se pudo borrar la rama {rama} de {repo}: {exc}")
        raise
    return int(pr["number"]), str(pr["html_url"]), str((commit or {}).get("commit", {}).get("sha", ""))


def revisar_pr(repo: str, numero: int, ruta: str) -> Tuple[str, str, Optional[str]]:
    """(estado, sha de la cabeza, contenido del archivo en la cabeza o None si se borró)."""
    token = _token(repo)
    pr = _pedir("GET", f"/repos/{repo}/pulls/{int(numero)}", token)
    estado = "fusionado" if pr.get("merged_at") else "cerrado" if pr.get("state") == "closed" else "abierto"
    sha = str((pr.get("head") or {}).get("sha", ""))
    if estado != "abierto" or not sha:
        return estado, sha, None
    try:
        archivo = _pedir("GET", f"/repos/{repo}/contents/{urllib.parse.quote(ruta)}?ref={sha}", token)
    except ErrorGitHub as exc:
        if exc.estado == 404:
            return estado, sha, None
        raise
    return estado, sha, base64.b64decode(archivo.get("content", "")).decode("utf-8", "replace")


def publicar_estado(repo: str, sha: str, ok: bool, descripcion: str, enlace: str) -> None:
    """El check `cloudops/guardrails` del commit. Pide su propio token: si la App no tiene el permiso, el PR sigue igual."""
    _pedir("POST", f"/repos/{repo}/statuses/{sha}", _token(repo, {"statuses": "write"}), {
        "state": "success" if ok else "failure", "context": CONTEXTO, "description": descripcion[:140], "target_url": enlace})
