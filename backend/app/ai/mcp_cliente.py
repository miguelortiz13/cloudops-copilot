"""
MCP como cliente (plan 11, IA-3): el chat y el diagnóstico usan herramientas de servidores MCP externos (p. ej. el
de GitHub para commits y PRs recientes de un servicio), solo las de una lista permitida y solo de lectura.

`MCP_SERVIDORES` (JSON): {"github": {"url": "https://api.githubcopilot.com/mcp/", "dominio": "operacion",
                                      "herramientas": ["list_commits", "get_pull_request", "list_pull_requests"]}}
El token de cada uno va en `MCP_TOKEN_<NOMBRE>` (secreto; para GitHub, un fine-grained PAT de solo lectura).

- Cada herramienta se publica como `<servidor>__<herramienta>`, con su esquema; el dominio decide qué perfil la ve.
- Lo que responde es de un tercero: pasa por las mismas guardas (argumentos validados, tamaño acotado, datos no
  confiables delimitados) que las herramientas propias.
- La lista de herramientas se cachea 10 minutos; un servidor caído no rompe el chat: sus herramientas no aparecen.
"""

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from app.ai.agente import Herramienta

TTL = 600
TIMEOUT = 15
_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def servidores() -> Dict[str, Dict[str, Any]]:
    try:
        datos = json.loads(os.getenv("MCP_SERVIDORES", "") or "{}")
    except ValueError:
        print("[mcp-cliente] MCP_SERVIDORES no es JSON válido.")
        return {}
    return {n: c for n, c in datos.items() if isinstance(c, dict) and re.fullmatch(r"[a-z][a-z0-9]{1,19}", n)
            and str(c.get("url", "")).startswith("https://") and isinstance(c.get("herramientas"), list)}


def _rpc(nombre: str, conf: Dict[str, Any], metodo: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cabeceras = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                 "MCP-Protocol-Version": "2025-06-18"}
    token = os.getenv(f"MCP_TOKEN_{nombre.upper()}", "")
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    r = requests.post(conf["url"], json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}},
                      headers=cabeceras, timeout=TIMEOUT)
    r.raise_for_status()
    texto = r.text
    if r.headers.get("Content-Type", "").startswith("text/event-stream"):  # respuesta en un evento SSE
        texto = next((l[5:].strip() for l in texto.splitlines() if l.startswith("data:")), "{}")
    msg = json.loads(texto)
    if "error" in msg:
        raise RuntimeError(str(msg["error"].get("message", "error")))
    return msg.get("result") or {}


def _herramientas_de(nombre: str, conf: Dict[str, Any]) -> List[Dict[str, Any]]:
    if nombre in _cache and time.monotonic() - _cache[nombre][0] < TTL:  # sin entrada = nunca listado (no comparar con 0)
        return _cache[nombre][1]
    try:
        lista = [t for t in _rpc(nombre, conf, "tools/list").get("tools", []) if t.get("name") in conf["herramientas"]]
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        print(f"[mcp-cliente] {nombre}: no se pudo listar herramientas ({type(exc).__name__}).")
        lista = []
    _cache[nombre] = (time.monotonic(), lista)
    return lista


def _llamar(nombre: str, conf: Dict[str, Any], herramienta: str, **argumentos) -> Dict[str, Any]:
    try:
        r = _rpc(nombre, conf, "tools/call", {"name": herramienta, "arguments": argumentos})
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        return {"error": f"{nombre} no respondió: {type(exc).__name__}"}
    texto = "\n".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
    return {"error": texto[:500] or "falló"} if r.get("isError") else {"fuente": nombre, "resultado": texto}


def herramientas(ve) -> List[Herramienta]:
    """Las herramientas externas que el perfil ve (`ve(dominio)`); sin MCP_SERVIDORES, ninguna."""
    salida = []
    for nombre, conf in servidores().items():
        if not ve(conf.get("dominio", "operacion")):
            continue
        for t in _herramientas_de(nombre, conf):
            esquema = t.get("inputSchema") or {"type": "object", "properties": {}}
            salida.append(Herramienta(
                f"{nombre}__{t['name']}", f"[{nombre}, externo] {str(t.get('description', ''))[:400]}",
                {"type": "object", "properties": esquema.get("properties", {}), **({"required": esquema["required"]} if esquema.get("required") else {})},
                lambda _n=nombre, _c=conf, _t=t["name"], **a: _llamar(_n, _c, _t, **a)))
    return salida
