"""MCP como cliente (plan 11, IA-3): herramientas externas permitidas, con guardas y sin romper el chat."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401

import requests  # noqa: E402

from app.ai import agente, mcp_cliente  # noqa: E402


class Resp:
    def __init__(self, cuerpo, sse=False):
        self.headers = {"Content-Type": "text/event-stream" if sse else "application/json"}
        self.text = f"event: message\ndata: {json.dumps(cuerpo)}\n\n" if sse else json.dumps(cuerpo)

    def raise_for_status(self):
        pass


def test_solo_las_permitidas_con_token_guardas_y_fallo_tolerado(monkeypatch):
    mcp_cliente._cache.clear()
    monkeypatch.setenv("MCP_SERVIDORES", json.dumps({
        "github": {"url": "https://mcp.example/", "herramientas": ["list_commits"]},
        "Malo": {"url": "https://x"}, "inseguro": {"url": "http://x", "herramientas": []}}))
    monkeypatch.setenv("MCP_TOKEN_GITHUB", "pat")
    pedidos = []

    def post(url, json, headers, timeout):
        pedidos.append((json["method"], headers.get("Authorization")))
        if json["method"] == "tools/list":
            return Resp({"jsonrpc": "2.0", "id": 1, "result": {"tools": [
                {"name": "list_commits", "description": "Commits", "inputSchema": {"type": "object", "properties": {"repo": {"type": "string"}}, "required": ["repo"]}},
                {"name": "delete_repository", "description": "Borra"}]}})
        return Resp({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": f"3 commits en {json['params']['arguments']['repo']}"}]}}, sse=True)

    monkeypatch.setattr(requests, "post", post)
    hs = mcp_cliente.herramientas(lambda d: True)
    assert [h.nombre for h in hs] == ["github__list_commits"]  # nada fuera de la lista, ni servidores mal configurados
    assert mcp_cliente.herramientas(lambda d: d != "operacion") == []  # el perfil sin Operación no la ve
    assert agente.ejecutar(hs[0], {"repo": "acme/pagos"}) == {"fuente": "github", "resultado": "3 commits en acme/pagos"}
    assert "error" in agente.ejecutar(hs[0], {})  # falta el requerido: lo frena la guarda, no llega al servidor
    assert pedidos == [("tools/list", "Bearer pat"), ("tools/call", "Bearer pat")]

    mcp_cliente._cache.clear()
    monkeypatch.setattr(requests, "post", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError()))
    assert mcp_cliente.herramientas(lambda d: True) == []  # caído: sin herramientas, el chat sigue
