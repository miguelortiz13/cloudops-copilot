"""
Vigía del job diario: avisa si no corrió.

El 17-nov el programador de Azure no lanzó el job y nadie se enteró: un job que no corre tampoco corre su paso de
avisos. Ahora el job deja la hora de su última corrida en `DATA_DIR/job/ultima.json` y k8s-watch (cada 10 minutos)
avisa una vez si pasan más de `MAX_HORAS` sin otra corrida, y otra vez cuando vuelve a correr.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from app.core import config

MAX_HORAS = 26  # corre a diario a las 06:00 UTC y puede tardar: un día y dos horas de margen


def _ruta() -> Path:
    return Path(config.DATA_DIR) / "job" / "ultima.json"


def _leer() -> Dict[str, Any]:
    try:
        return json.loads(_ruta().read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _escribir(datos: Dict[str, Any]) -> None:
    ruta = _ruta()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos))
    temporal.replace(ruta)


def marcar(estado: str, ahora: Optional[datetime] = None) -> None:
    """Lo llama el job al terminar (ok o con errores: lo que se vigila es que corra)."""
    _escribir({**_leer(), "at": (ahora or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "estado": estado})


def revisar(url: str, ahora: Optional[datetime] = None) -> Optional[str]:
    """Desde k8s-watch: avisa del atraso una vez y de la vuelta una vez. Devuelve lo que avisó, o None."""
    from app.core import avisos

    ahora = ahora or datetime.now(timezone.utc)
    d = _leer()
    if not d.get("at"):
        return None  # todavía no corrió con esta versión: nada que comparar
    ultima = datetime.fromisoformat(d["at"])
    atrasado = ahora - ultima > timedelta(hours=MAX_HORAS)
    avisado = d.get("avisado_atraso")
    if atrasado and avisado != d["at"]:
        horas = int((ahora - ultima).total_seconds() // 3600)
        mensaje = {"titulo": "El job diario no corrió", "enlace": f"{config.FRONTEND_URL}/#/plataforma/estado",
                   "lineas": [f"La última corrida fue hace {horas} h ({d['at']} UTC). Costos, inventario y hallazgos no se "
                              "actualizan hasta que vuelva a correr.",
                              "Lánzalo a mano: `az containerapp job start -n <job> -g <grupo>` (runbook: job diario)."]}
        avisos.publicar(url, mensaje, dominio="plataforma", tipo="job_atrasado", severidad="alta", clave=f"job-atrasado:{d['at']}")
        _escribir({**d, "avisado_atraso": d["at"]})
        return "atrasado"
    if not atrasado and avisado and avisado != d["at"]:
        avisos.publicar(url, {"titulo": "El job diario volvió a correr", "enlace": f"{config.FRONTEND_URL}/#/plataforma/estado",
                              "lineas": [f"Última corrida: {d['at']} UTC ({d.get('estado', 'ok')})."]},
                        dominio="plataforma", tipo="job_atrasado", severidad="info", clave=f"job-al-dia:{d['at']}", color=0x22C55E)
        _escribir({k: v for k, v in d.items() if k != "avisado_atraso"})
        return "al_dia"
    return None
