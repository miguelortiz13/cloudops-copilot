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


def _token(repo: str) -> str:
    """Token de instalación para un solo repositorio."""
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
        "repositories": [repo.split("/", 1)[1]], "permissions": {"contents": "write", "pull_requests": "write"}})["token"]


def abrir_pr(repo: str, base: str, rama: str, ruta: str, contenido: str, titulo: str, cuerpo: str,
             exige_privado: bool = False) -> Tuple[int, str]:
    """Un PR que agrega un archivo. Devuelve (número, url). Si algo falla después de crear la rama, la borra."""
    token = _token(repo)
    if exige_privado and _pedir("GET", f"/repos/{repo}", token).get("private") is not True:
        raise ErrorGitHub(f"{repo} está declarado privado y no lo es: no se escribe nada en él.")
    archivo = urllib.parse.quote(ruta)
    try:
        _pedir("GET", f"/repos/{repo}/contents/{archivo}?ref={urllib.parse.quote(base, safe='')}", token)
    except ErrorGitHub as exc:
        if exc.estado != 404:
            raise
    else:
        raise ErrorGitHub(f"Ya existe {ruta} en {base}: elige otro nombre.", 422)
    sha = _pedir("GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(base)}", token)["object"]["sha"]
    _pedir("POST", f"/repos/{repo}/git/refs", token, {"ref": f"refs/heads/{rama}", "sha": sha})
    try:
        _pedir("PUT", f"/repos/{repo}/contents/{archivo}", token, {
            "message": titulo, "content": base64.b64encode(contenido.encode()).decode(), "branch": rama})
        pr = _pedir("POST", f"/repos/{repo}/pulls", token, {"title": titulo, "head": rama, "base": base, "body": cuerpo})
    except ErrorGitHub:
        try:
            _pedir("DELETE", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(rama)}", token)
        except ErrorGitHub as exc:
            print(f"[github] No se pudo borrar la rama {rama} de {repo}: {exc}")
        raise
    return int(pr["number"]), str(pr["html_url"])


def estado_pr(repo: str, numero: int) -> str:
    """abierto, fusionado o cerrado."""
    pr = _pedir("GET", f"/repos/{repo}/pulls/{int(numero)}", _token(repo))
    return "fusionado" if pr.get("merged_at") else "cerrado" if pr.get("state") == "closed" else "abierto"
