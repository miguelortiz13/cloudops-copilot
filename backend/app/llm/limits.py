"""
Limite de uso del modelo por usuario.

Cada pregunta al chat, al agente de Kubernetes o al generador de IaC con IA
cuesta tokens. El limite evita que un usuario (o un script con su token)
agote la cuota del proveedor o dispare el gasto.

Ventanas deslizantes de una hora y de un dia. Con base de datos, cada uso es
una marca en `usage_marks`, compartida por todas las replicas del API (plan 15,
A1); sin base (desarrollo local), en memoria. Dos replicas que cuentan a la vez
pueden dejar pasar una consulta de mas: el limite es de costo, no de seguridad.
"""

import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional, Tuple

from app.core import config

HORA, DIA = 3600, 86400


class LimiteExcedido(Exception):
    def __init__(self, mensaje: str, reintentar_en: int):
        super().__init__(mensaje)
        self.reintentar_en = reintentar_en


_uso: Dict[str, Deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def _limites() -> Tuple[int, int]:
    return config.LLM_MAX_REQUESTS_PER_HOUR, config.LLM_MAX_REQUESTS_PER_DAY


def _marcas_en_base(clave: str, ahora: float, anotar: bool) -> Optional[List[float]]:
    """Las marcas del último día de `clave` (y anota la nueva). None si no hay base o no respondió."""
    from sqlalchemy import delete, select

    from app.db import engine as db
    from app.db.models import UsageMark

    if not db.is_configured():
        return None
    a_fecha = lambda t: datetime.fromtimestamp(t, tz=timezone.utc)  # noqa: E731
    try:
        with db.session_scope() as s:
            s.execute(delete(UsageMark).where(UsageMark.key == clave, UsageMark.at <= a_fecha(ahora - DIA)))
            marcas = sorted((m if m.tzinfo else m.replace(tzinfo=timezone.utc)).timestamp()
                            for m in s.scalars(select(UsageMark.at).where(UsageMark.key == clave)))
            if anotar:
                s.add(UsageMark(key=clave, at=a_fecha(ahora)))
            return marcas
    except Exception as exc:  # noqa: BLE001 — sin base el cupo sigue en memoria: nunca deja al chat sin responder
        print(f"[limites] Cupo en memoria: la base no respondió ({type(exc).__name__}).")
        return None


def tomar(clave: str, por_hora: int, por_dia: int = 0, ahora: Optional[float] = None) -> Dict[str, int]:
    """Cuenta un uso de `clave` contra sus topes (0 = sin tope) o lanza LimiteExcedido. Devuelve lo que queda."""
    ahora = time.time() if ahora is None else ahora

    def revisar(marcas: List[float]) -> int:
        en_hora = [t for t in marcas if t > ahora - HORA]
        en_dia = [t for t in marcas if t > ahora - DIA]
        if por_dia and len(en_dia) >= por_dia:
            raise LimiteExcedido(f"Llegaste al límite de {por_dia} consultas al modelo por día.", int(en_dia[0] + DIA - ahora) + 1)
        if por_hora and len(en_hora) >= por_hora:
            raise LimiteExcedido(f"Llegaste al límite de {por_hora} consultas al modelo por hora.", int(en_hora[0] + HORA - ahora) + 1)
        return len(en_hora), len(en_dia)

    def queda(en_hora: int, en_dia: int) -> Dict[str, int]:
        return {"hora": por_hora - en_hora - 1 if por_hora else -1, "dia": por_dia - en_dia - 1 if por_dia else -1}

    # Primero se mira sin anotar: un uso rechazado no consume cupo.
    marcas = _marcas_en_base(clave, ahora, anotar=False)
    if marcas is not None:
        en_hora, en_dia = revisar(marcas)
        _marcas_en_base(clave, ahora, anotar=True)
        return queda(en_hora, en_dia)
    with _lock:
        marcas_memoria = _uso[clave]
        while marcas_memoria and marcas_memoria[0] <= ahora - DIA:
            marcas_memoria.popleft()
        en_hora, en_dia = revisar(list(marcas_memoria))
        marcas_memoria.append(ahora)
        return queda(en_hora, en_dia)


def consumir(usuario: str, ahora: Optional[float] = None, por_hora: Optional[int] = None, factor: int = 1) -> Dict[str, int]:
    """
    Registra una peticion o lanza LimiteExcedido. Devuelve lo que queda. `por_hora`: un tope propio menor.
    `factor`: cuota mayor aprobada (fase 8.4), multiplica los limites generales.
    """
    general, por_dia = (n * factor for n in _limites())
    por_hora = min(por_hora, general or por_hora) if por_hora else general
    return tomar(usuario, por_hora, por_dia, ahora)


def reiniciar() -> None:
    """Olvida todos los usos (pruebas): los de la memoria y, si hay base, los de la tabla."""
    with _lock:
        _uso.clear()
    from app.db import engine as db

    if db.is_configured():
        from sqlalchemy import delete

        from app.db.models import UsageMark

        try:
            with db.session_scope() as s:
                s.execute(delete(UsageMark))
        except Exception:  # noqa: BLE001 — una base sin la tabla todavía (pruebas que no la crean)
            pass


def exigir_cupo(usuario: str) -> None:
    """
    Para los endpoints: consume una consulta del usuario o responde 429.

    Solo cuenta si hay un modelo configurado: las respuestas del motor de
    reglas no cuestan y no tienen limite.
    """
    from fastapi import HTTPException

    from app import llm

    if not llm.disponible():
        return
    from app.dominios.plataforma.accesos import factor_de_cuota

    try:
        consumir(usuario, factor=factor_de_cuota(usuario))
    except LimiteExcedido as exc:
        minutos = max(1, round(exc.reintentar_en / 60))
        raise HTTPException(
            status_code=429,
            detail=f"{exc} Vuelve a intentarlo en {minutos} min.",
            headers={"Retry-After": str(exc.reintentar_en)},
        )
