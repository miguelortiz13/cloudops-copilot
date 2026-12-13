"""
Azure OpenAI (plan 15, A7): los datos operativos no salen del tenant. Misma interfaz que Gemini (generar, herramientas y
embeddings), sobre la REST de Azure OpenAI con la **identidad administrada** del API (rol *Cognitive Services OpenAI
User*): sin claves ni SDK nuevo.

    LLM_PROVIDER=azure-openai
    AZURE_OPENAI_ENDPOINT=https://<recurso>.openai.azure.com
    AZURE_OPENAI_DEPLOYMENT=<despliegue de chat>            (p. ej. gpt-4.1-mini)
    AZURE_OPENAI_EMBEDDINGS_DEPLOYMENT=<despliegue>         (opcional; p. ej. text-embedding-3-small)
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

import requests

from app.llm.base import Llamada, LLMError, Paso, Respuesta

VERSION = "2024-10-21"
ALCANCE = "https://cognitiveservices.azure.com/.default"


class AzureOpenAI:
    nombre = "azure-openai"

    def __init__(self, endpoint: str, despliegue: str, timeout_segundos: int = 60, despliegue_embeddings: str = "", credencial=None):
        if not endpoint.startswith("https://"):
            raise ValueError("AZURE_OPENAI_ENDPOINT debe ser https://<recurso>.openai.azure.com")
        self._base, self.modelo, self._timeout = endpoint.rstrip("/"), despliegue, timeout_segundos
        self._embeddings = despliegue_embeddings
        # Identifica los vectores de la base de conocimiento (app/ai/conocimiento.py): otro modelo, otro espacio.
        self.modelo_embeddings = f"azure-openai:{despliegue_embeddings}" if despliegue_embeddings else None
        if credencial is None:
            from azure.identity import DefaultAzureCredential

            credencial = DefaultAzureCredential(managed_identity_client_id=os.getenv("AZURE_MANAGED_IDENTITY_CLIENT_ID") or None)
        self._credencial = credencial

    def _post(self, despliegue: str, ruta: str, cuerpo: Dict[str, Any]) -> Dict[str, Any]:
        try:
            token = self._credencial.get_token(ALCANCE).token
            r = requests.post(f"{self._base}/openai/deployments/{despliegue}/{ruta}", params={"api-version": VERSION}, json=cuerpo,
                              headers={"Authorization": f"Bearer {token}"}, timeout=self._timeout)
        except Exception as exc:  # noqa: BLE001 — red, token o timeout: todo es "no respondió"
            raise LLMError(f"Azure OpenAI no respondió: {type(exc).__name__}: {str(exc)[:300]}") from exc
        if r.status_code != 200:
            try:
                mensaje = (r.json().get("error") or {}).get("message", "")
            except ValueError:
                mensaje = r.text
            raise LLMError(f"Azure OpenAI respondió {r.status_code}: {str(mensaje)[:300]}")
        return r.json()

    @staticmethod
    def _uso(r: Dict[str, Any]):
        uso = r.get("usage") or {}
        return uso.get("prompt_tokens"), uso.get("completion_tokens")

    def generar(self, sistema: str, mensaje: str, temperatura: float = 0.2,
                json: bool = False, max_tokens: Optional[int] = None) -> Respuesta:
        inicio = time.monotonic()
        cuerpo: Dict[str, Any] = {"messages": [{"role": "system", "content": sistema}, {"role": "user", "content": mensaje}],
                                  "temperature": temperatura}
        if max_tokens:
            cuerpo["max_tokens"] = max_tokens
        if json:
            cuerpo["response_format"] = {"type": "json_object"}
        r = self._post(self.modelo, "chat/completions", cuerpo)
        texto = ((r.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        if not texto.strip():
            raise LLMError(f"Azure OpenAI devolvió una respuesta vacía (motivo: {(r.get('choices') or [{}])[0].get('finish_reason')}).")
        entrada, salida = self._uso(r)
        return Respuesta(texto=texto.strip(), modelo=self.modelo, tokens_entrada=entrada, tokens_salida=salida,
                         segundos=round(time.monotonic() - inicio, 2))

    def embeber(self, textos: List[str], consulta: bool = False, modelo: str = "", dimension: int = 768) -> List[List[float]]:
        """Un vector por texto, en lotes de 100; `modelo` se ignora: vale el despliegue de embeddings configurado."""
        if not self._embeddings:
            raise LLMError("No hay despliegue de embeddings (AZURE_OPENAI_EMBEDDINGS_DEPLOYMENT).")
        vectores: List[List[float]] = []
        for i in range(0, len(textos), 100):
            lote = textos[i:i + 100]
            r = self._post(self._embeddings, "embeddings", {"input": lote, "dimensions": dimension})
            datos = sorted(r.get("data") or [], key=lambda d: d.get("index", 0))
            if len(datos) != len(lote):
                raise LLMError(f"El despliegue {self._embeddings} devolvió {len(datos)} vectores para {len(lote)} textos.")
            vectores += [list(d["embedding"]) for d in datos]
        return vectores

    # ------------------------------------------------------------ herramientas (app/ai)

    def iniciar(self, mensaje: str) -> list:
        return [{"role": "user", "content": mensaje}]

    def paso(self, sistema: str, historial: list, herramientas: list) -> Paso:
        cuerpo: Dict[str, Any] = {"messages": [{"role": "system", "content": sistema}, *historial], "temperature": 0.2}
        if herramientas:
            cuerpo["tools"] = [{"type": "function", "function": {"name": h["nombre"], "description": h["descripcion"],
                                                                  "parameters": h["parametros"]}} for h in herramientas]
        r = self._post(self.modelo, "chat/completions", cuerpo)
        mensaje = ((r.get("choices") or [{}])[0].get("message")) or {}
        historial.append({k: v for k, v in mensaje.items() if k in ("role", "content", "tool_calls")})
        llamadas = []
        for c in mensaje.get("tool_calls") or []:
            try:
                argumentos = json.loads(c["function"].get("arguments") or "{}")
            except ValueError:
                argumentos = {}
            llamadas.append(Llamada(nombre=c["function"]["name"], argumentos=argumentos if isinstance(argumentos, dict) else {}))
        texto = None if llamadas else ((mensaje.get("content") or "").strip() or None)
        if not llamadas and not texto:
            raise LLMError(f"Azure OpenAI devolvió una respuesta vacía (motivo: {(r.get('choices') or [{}])[0].get('finish_reason')}).")
        entrada, salida = self._uso(r)
        return Paso(texto=texto, llamadas=llamadas, tokens_entrada=entrada, tokens_salida=salida)

    def agregar_resultados(self, historial: list, resultados: list) -> None:
        # Cada resultado responde al tool_call del último turno, en el mismo orden.
        ids = [c["id"] for c in (historial[-1].get("tool_calls") or [])] if historial else []
        for i, (llamada, dato) in enumerate(resultados):
            historial.append({"role": "tool", "tool_call_id": ids[i] if i < len(ids) else f"llamada-{i}",
                              "content": json.dumps(dato, ensure_ascii=False, default=str)})
