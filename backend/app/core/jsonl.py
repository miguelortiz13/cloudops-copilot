"""
Registros de una línea por evento en el File Share (avisos, trazas), seguros con varias réplicas (plan 15, A1).

Dos máquinas que agregan al mismo archivo en Azure Files pueden mezclar o perder líneas: cada escritor (réplica del
API o job) tiene su archivo `AAAA-MM.<escritor>.jsonl` y la lectura junta los del mes, incluido el `AAAA-MM.jsonl` de
antes. Sin abrir la base: los jobs que avisan no la despiertan.
"""

import json
import os
import re
import socket
from pathlib import Path
from typing import Any, Dict, Iterable, List


def escritor() -> str:
    """Quién escribe: CLOUDOPS_ESCRITOR (los jobs, en Terraform), la réplica de Container Apps o el host."""
    nombre = os.getenv("CLOUDOPS_ESCRITOR") or os.getenv("CONTAINER_APP_REPLICA_NAME") or socket.gethostname()
    return re.sub(r"[^A-Za-z0-9_-]", "-", nombre)[:80] or "local"


def anotar(carpeta: Path, mes: str, entrada: Dict[str, Any]) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    with open(carpeta / f"{mes}.{escritor()}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entrada, ensure_ascii=False, default=str) + "\n")


def leer(carpeta: Path, meses: Iterable[str]) -> List[Dict[str, Any]]:
    filas: List[Dict[str, Any]] = []
    for mes in meses:
        for ruta in sorted({*carpeta.glob(f"{mes}.jsonl"), *carpeta.glob(f"{mes}.*.jsonl")}):
            with open(ruta, encoding="utf-8") as f:
                filas += [json.loads(linea) for linea in f if linea.strip()]
    return filas
