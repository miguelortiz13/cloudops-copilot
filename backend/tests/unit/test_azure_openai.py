"""Azure OpenAI (plan 15, A7): la REST simulada, nunca la real."""

import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import conftest  # noqa: E402,F401

import pytest  # noqa: E402

from app import llm  # noqa: E402
from app.core import config  # noqa: E402
from app.llm import azure_openai  # noqa: E402
from app.llm.base import Llamada, LLMError  # noqa: E402

CRED = SimpleNamespace(get_token=lambda alcance: SimpleNamespace(token="t"))


class OpenAIFalso:
    def __init__(self, respuestas):
        self.respuestas, self.pedidos = list(respuestas), []

    def __call__(self, url, params=None, json=None, headers=None, timeout=None):
        self.pedidos.append((url, json, headers))
        codigo, cuerpo = self.respuestas.pop(0)
        return SimpleNamespace(status_code=codigo, json=lambda: cuerpo, text=str(cuerpo))


def modelo(monkeypatch, *respuestas, embeddings="emb"):
    falso = OpenAIFalso(respuestas)
    monkeypatch.setattr(azure_openai.requests, "post", falso)
    return azure_openai.AzureOpenAI("https://pos.openai.azure.com/", "gpt", 30, embeddings, credencial=CRED), falso


def test_genera_con_la_identidad_y_cuenta_los_tokens(monkeypatch):
    m, falso = modelo(monkeypatch, (200, {"choices": [{"message": {"content": " {\"ok\": true} "}}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}}))
    r = m.generar("sistema", "hola", json=True, max_tokens=50)
    assert (r.texto, r.tokens_entrada, r.tokens_salida, r.modelo) == ('{"ok": true}', 9, 3, "gpt")
    url, cuerpo, cabeceras = falso.pedidos[0]
    assert url == "https://pos.openai.azure.com/openai/deployments/gpt/chat/completions" and cabeceras["Authorization"] == "Bearer t"
    assert cuerpo["response_format"] == {"type": "json_object"} and cuerpo["max_tokens"] == 50 and cuerpo["messages"][0]["role"] == "system"


def test_herramientas_ida_y_vuelta(monkeypatch):
    llamada = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "hallazgos", "arguments": "{\"severidad\": \"alta\"}"}}]}}]}
    final = {"choices": [{"message": {"role": "assistant", "content": "Hay 2 hallazgos altos."}}]}
    m, falso = modelo(monkeypatch, (200, llamada), (200, final))
    historial = m.iniciar("¿qué hay?")
    paso = m.paso("sistema", historial, [{"nombre": "hallazgos", "descripcion": "Lista", "parametros": {"type": "object"}}])
    assert paso.llamadas == [Llamada(nombre="hallazgos", argumentos={"severidad": "alta"})] and paso.texto is None
    assert falso.pedidos[0][1]["tools"][0]["function"]["name"] == "hallazgos"
    m.agregar_resultados(historial, [(paso.llamadas[0], {"total": 2})])
    assert historial[-1] == {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"total": 2})}
    assert m.paso("sistema", historial, []).texto == "Hay 2 hallazgos altos."
    assert [x["role"] for x in falso.pedidos[1][1]["messages"]] == ["system", "user", "assistant", "tool"]


def test_embeddings_en_orden_y_errores_como_llmerror(monkeypatch):
    m, falso = modelo(monkeypatch, (200, {"data": [{"index": 1, "embedding": [0.2]}, {"index": 0, "embedding": [0.1]}]}),
                      (429, {"error": {"message": "Rate limit"}}))
    assert m.embeber(["a", "b"]) == [[0.1], [0.2]] and falso.pedidos[0][1]["dimensions"] == 768
    assert m.modelo_embeddings == "azure-openai:emb"  # la base de conocimiento no mezcla vectores de otro modelo
    with pytest.raises(LLMError, match="429: Rate limit"):
        m.generar("s", "m")
    sin, _ = modelo(monkeypatch, embeddings="")
    with pytest.raises(LLMError, match="EMBEDDINGS_DEPLOYMENT"):
        sin.embeber(["a"])


def test_se_elige_por_configuracion(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "azure-openai")
    monkeypatch.setattr(config, "AZURE_OPENAI_ENDPOINT", "https://pos.openai.azure.com")
    monkeypatch.setattr(config, "AZURE_OPENAI_DEPLOYMENT", "gpt")
    monkeypatch.setattr(azure_openai.AzureOpenAI, "__init__", lambda self, *a, **k: setattr(self, "modelo", a[1]))
    monkeypatch.setattr(llm, "_iniciado", False)  # que vuelva a elegir según la configuración
    monkeypatch.setattr(llm, "_proveedor", None)
    try:
        assert llm.proveedor().nombre == "azure-openai" and llm.disponible() and llm.con_herramientas()
    finally:
        llm.reiniciar()
