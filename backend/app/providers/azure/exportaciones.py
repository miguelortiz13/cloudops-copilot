"""
Costos desde las exportaciones FOCUS de Cost Management (plan 15, A3).

Con decenas de suscripciones, consultar Cost Management una por una choca con su límite de tasa (429). Una exportación
FOCUS programada (diaria, mes en curso) en un *management group* o cuenta de facturación deja en un storage los costos de
todas las suscripciones: aquí se leen con la identidad administrada (rol *Storage Blob Data Reader*), sin consultas a la
API de costos.

Estructura que escribe Cost Management (por mes y por ejecución, que reescribe el mes en curso cada día):

    <prefijo>/<AAAAMMDD-AAAAMMDD>/<id de ejecución>/part_*.csv[.gz]

Por cada mes se toma solo la ejecución más reciente. `COST_EXPORT_URL` = https://<cuenta>.blob.core.windows.net/<contenedor>/<prefijo>
"""

import csv
import gzip
import io
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote, urlparse

import requests

VERSION_API = "2023-11-03"
MES = re.compile(r"(\d{8})-(\d{8})")


class ErrorExportacion(RuntimeError):
    pass


def _suscripcion(sub_account_id: str) -> str:
    """FOCUS SubAccountId: "/subscriptions/<id>" en Azure (o el id solo)."""
    return sub_account_id.rstrip("/").rsplit("/", 1)[-1].lower()


def filas_focus(texto: Iterable[str], subs: Sequence[str], desde: date) -> Dict[Tuple[date, str, str, str], Tuple[Decimal, Decimal, str]]:
    """
    Suma por (día, suscripción, recurso, servicio) las filas FOCUS de las suscripciones pedidas desde `desde`.
    Columnas FOCUS 1.0: ChargePeriodStart, SubAccountId, ResourceId, ServiceName, BilledCost, EffectiveCost, BillingCurrency.
    """
    pedidas = {s.lower() for s in subs}
    sumas: Dict[Tuple[date, str, str, str], Tuple[Decimal, Decimal, str]] = {}
    for f in csv.DictReader(texto):
        sub = _suscripcion(f.get("SubAccountId") or "")
        if sub not in pedidas:
            continue
        dia = date.fromisoformat((f.get("ChargePeriodStart") or "")[:10])
        if dia < desde:
            continue
        clave = (dia, sub, (f.get("ResourceId") or "").lower(), (f.get("ServiceName") or "")[:200])
        facturado, efectivo = Decimal(f.get("BilledCost") or "0"), Decimal(f.get("EffectiveCost") or f.get("BilledCost") or "0")
        previo = sumas.get(clave)
        sumas[clave] = ((previo[0] + facturado, previo[1] + efectivo, previo[2]) if previo
                        else (facturado, efectivo, (f.get("BillingCurrency") or "USD")[:3].upper()))
    return sumas


def ultimas_ejecuciones(blobs: Sequence[Tuple[str, datetime]], desde: date) -> List[str]:
    """
    De los blobs (nombre, última modificación), las partes de la ejecución más reciente de cada mes que toca la ventana.
    Una ejecución es la carpeta que contiene las partes; la más reciente es la de la última modificación mayor.
    """
    por_mes: Dict[str, Dict[str, List[Tuple[str, datetime]]]] = defaultdict(lambda: defaultdict(list))
    for nombre, modificado in blobs:
        if not re.search(r"\.csv(\.gz)?$", nombre):
            continue
        partes = nombre.split("/")
        mes = next((p for p in partes if MES.fullmatch(p)), None)
        if mes is None or date.fromisoformat(f"{mes[9:13]}-{mes[13:15]}-{mes[15:17]}") < desde:
            continue  # el mes termina antes de la ventana
        ejecucion = "/".join(partes[:-1])
        por_mes[mes][ejecucion].append((nombre, modificado))
    salida: List[str] = []
    for ejecuciones in por_mes.values():
        ultima = max(ejecuciones.values(), key=lambda ps: max(m for _, m in ps))
        salida += sorted(n for n, _ in ultima)
    return salida


class ExportacionesFocus:
    """Lee las exportaciones con la REST de Blob Storage (sin SDK de storage) y un token de la identidad administrada."""

    def __init__(self, url: str, credencial, sesion: Optional[requests.Session] = None):
        u = urlparse(url)
        if u.scheme != "https" or not u.netloc.endswith(".blob.core.windows.net"):
            raise ValueError("COST_EXPORT_URL debe ser https://<cuenta>.blob.core.windows.net/<contenedor>/<prefijo>")
        contenedor, _, prefijo = u.path.lstrip("/").partition("/")
        self._base, self._contenedor, self._prefijo = f"https://{u.netloc}", contenedor, prefijo.strip("/")
        self._credencial, self._sesion = credencial, sesion or requests.Session()

    def _get(self, url: str, **params) -> requests.Response:
        token = self._credencial.get_token("https://storage.azure.com/.default").token
        r = self._sesion.get(url, params=params, timeout=60, headers={"Authorization": f"Bearer {token}", "x-ms-version": VERSION_API})
        if r.status_code != 200:
            detalle = "falta el rol Storage Blob Data Reader" if r.status_code == 403 else r.text[:200]
            raise ErrorExportacion(f"Blob Storage respondió {r.status_code}: {detalle}")
        return r

    def _listar(self) -> List[Tuple[str, datetime]]:
        blobs, marcador = [], None
        while True:
            params = {"restype": "container", "comp": "list", "prefix": self._prefijo + "/" if self._prefijo else ""}
            if marcador:
                params["marker"] = marcador
            raiz = ET.fromstring(self._get(f"{self._base}/{self._contenedor}", **params).content)
            for b in raiz.iter("Blob"):
                modificado = b.findtext("Properties/Last-Modified") or ""
                blobs.append((b.findtext("Name") or "", datetime.strptime(modificado, "%a, %d %b %Y %H:%M:%S %Z")))
            marcador = raiz.findtext("NextMarker")
            if not marcador:
                return blobs

    def leer(self, subs: Sequence[str], desde: date) -> Dict[Tuple[date, str, str, str], Tuple[Decimal, Decimal, str]]:
        partes = ultimas_ejecuciones(self._listar(), desde)
        if not partes:
            raise ErrorExportacion(f"No hay exportaciones FOCUS desde {desde.isoformat()} en {self._contenedor}/{self._prefijo}.")
        total: Dict[Tuple[date, str, str, str], Tuple[Decimal, Decimal, str]] = {}
        for nombre in partes:
            contenido = self._get(f"{self._base}/{self._contenedor}/{quote(nombre)}").content
            if nombre.endswith(".gz"):
                contenido = gzip.decompress(contenido)
            for clave, (facturado, efectivo, moneda) in filas_focus(io.StringIO(contenido.decode("utf-8-sig")), subs, desde).items():
                previo = total.get(clave)
                total[clave] = (previo[0] + facturado, previo[1] + efectivo, previo[2]) if previo else (facturado, efectivo, moneda)
        return total
