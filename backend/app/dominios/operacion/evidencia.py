"""
Bóveda de evidencia y bitácora de continuidad (fase 10.3, plan 16).

Cada pieza (adjunto, reporte de prueba, plan aprobado, exportación) va a un contenedor de Blob Storage con política de
inmutabilidad por tiempo: `evidencia-2a` (2 años) o, para los servicios del sector salud, `evidencia-10a` (10 años). En la
base queda su SHA-256, quién la subió y cuándo; verificarla vuelve a leer el archivo y compara el hash.

- Nunca se sobrescribe: el nombre del blob lleva el hash y la escritura usa `If-None-Match: *`. El mismo archivo subido
  dos veces es el mismo blob, con dos registros.
- No hay ruta para borrar ni cambiar evidencia ni bitácora: lo nuevo se agrega.
- Sin `EVIDENCE_ACCOUNT` (desarrollo), los archivos van a DATA_DIR y el estado dice que no son inmutables.
"""

import hashlib
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from sqlalchemy import select

from app.core import config
from app.db import engine as db
from app.db.models import ContinuityLog, Evidence, Service, ServiceContinuity

MAX_BYTES = 25 * 1024 * 1024
TIPOS = ("adjunto", "reporte", "plan", "exportacion")
ENTRADAS = ("nota", "decision", "comunicacion")  # las que escribe una persona; evidencia y verificacion las agrega la plataforma
CONTENEDOR = {2: "evidencia-2a", 10: "evidencia-10a"}
SCOPE = "https://storage.azure.com/.default"
VERSION = "2021-08-06"
TIMEOUT = 60


class Invalida(ValueError):
    pass


class NoDisponible(RuntimeError):
    pass


# ---------------------------------------------------------------- almacenes

class Blob:
    """Blob Storage con la identidad administrada del API (Storage Blob Data Contributor sobre los dos contenedores)."""

    inmutable = True

    def __init__(self, cuenta: str, credenciales):
        if credenciales is None:
            raise NoDisponible("Sin credenciales de Azure para la bóveda de evidencia.")
        self.base, self.cred = f"https://{cuenta}.blob.core.windows.net", credenciales

    def _h(self, **extra) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.cred.get_token(SCOPE).token}", "x-ms-version": VERSION, **extra}

    def guardar(self, contenedor: str, nombre: str, datos: bytes, tipo: str) -> None:
        try:
            r = requests.put(f"{self.base}/{contenedor}/{nombre}", data=datos, timeout=TIMEOUT, headers=self._h(**{
                "x-ms-blob-type": "BlockBlob", "Content-Type": tipo, "If-None-Match": "*"}))
        except requests.RequestException as exc:
            raise NoDisponible(f"La bóveda no respondió: {type(exc).__name__}") from None
        # 409/412: ya existe ese blob, y su nombre lleva el hash: es el mismo contenido.
        if r.status_code not in (201, 409, 412):
            raise NoDisponible(f"La bóveda respondió {r.status_code} al guardar.")

    def leer(self, contenedor: str, nombre: str) -> bytes:
        try:
            r = requests.get(f"{self.base}/{contenedor}/{nombre}", headers=self._h(), timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise NoDisponible(f"La bóveda no respondió: {type(exc).__name__}") from None
        if r.status_code == 404:
            raise NoDisponible("El archivo ya no está en la bóveda.")
        if r.status_code != 200:
            raise NoDisponible(f"La bóveda respondió {r.status_code} al leer.")
        return r.content

    def politicas(self) -> Dict[str, Optional[bool]]:
        """Contenedor → tiene política de inmutabilidad (None si no se pudo leer)."""
        salida: Dict[str, Optional[bool]] = {}
        for c in CONTENEDOR.values():
            try:
                r = requests.get(f"{self.base}/{c}?restype=container", headers=self._h(), timeout=20)
                salida[c] = r.headers.get("x-ms-has-immutability-policy", "").lower() == "true" if r.status_code == 200 else None
            except requests.RequestException:
                salida[c] = None
        return salida


class Local:
    """DATA_DIR/evidencia: para desarrollo y pruebas. No sobrescribe, pero no es inmutable."""

    inmutable = False

    def __init__(self, raiz: Path):
        self.raiz = raiz

    def guardar(self, contenedor: str, nombre: str, datos: bytes, tipo: str) -> None:
        ruta = self.raiz / contenedor / nombre
        if ruta.exists():
            return
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(datos)

    def leer(self, contenedor: str, nombre: str) -> bytes:
        ruta = self.raiz / contenedor / nombre
        if not ruta.exists():
            raise NoDisponible("El archivo ya no está en la bóveda.")
        return ruta.read_bytes()

    def politicas(self) -> Dict[str, Optional[bool]]:
        return {c: False for c in CONTENEDOR.values()}


def almacen(credenciales=None):
    return Blob(config.EVIDENCE_ACCOUNT, credenciales) if config.EVIDENCE_ACCOUNT else Local(Path(config.DATA_DIR) / "evidencia")


# ---------------------------------------------------------------- evidencia

def _nombre_seguro(nombre: str) -> str:
    plano = unicodedata.normalize("NFKD", Path(nombre or "archivo").name).encode("ascii", "ignore").decode()
    limpio = re.sub(r"[^A-Za-z0-9._-]+", "-", plano).strip("-.")[:150]
    return limpio or "archivo"


def _anios(s, slug: Optional[str]) -> int:
    if not slug:
        return 2
    salud = s.scalar(select(ServiceContinuity.health_sector).join(Service, Service.id == ServiceContinuity.service_id)
                     .where(Service.slug == slug))
    return 10 if salud else 2


def _json(e: Evidence) -> Dict[str, Any]:
    return {"id": e.id, "service": e.service_slug, "kind": e.kind, "filename": e.filename, "content_type": e.content_type,
            "size": e.size, "sha256": e.sha256, "container": e.container, "description": e.description,
            "retention_years": e.retention_years, "uploaded_by": e.uploaded_by, "uploaded_at": e.uploaded_at.isoformat(),
            "verified_at": e.verified_at.isoformat() if e.verified_at else None, "verified_ok": e.verified_ok}


def subir(datos: bytes, nombre: str, tipo_contenido: str, slug: Optional[str], tipo: str, descripcion: Optional[str], actor: str,
          credenciales=None) -> Dict[str, Any]:
    if tipo not in TIPOS:
        raise Invalida(f"Tipo de evidencia {tipo!r}: usa {', '.join(TIPOS)}.")
    if not datos:
        raise Invalida("El archivo está vacío.")
    if len(datos) > MAX_BYTES:
        raise Invalida(f"El archivo supera {MAX_BYTES // (1024 * 1024)} MB.")
    huella = hashlib.sha256(datos).hexdigest()
    archivo = _nombre_seguro(nombre)
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        if slug and s.scalar(select(Service.id).where(Service.slug == slug)) is None:
            raise Invalida("No existe ese servicio.")
        anios = _anios(s, slug)
    contenedor, blob = CONTENEDOR[anios], f"{huella[:2]}/{huella}/{archivo}"
    almacen(credenciales).guardar(contenedor, blob, datos, tipo_contenido or "application/octet-stream")
    with db.session_scope() as s:
        e = Evidence(service_slug=slug, kind=tipo, filename=(nombre or archivo)[:200], content_type=(tipo_contenido or "application/octet-stream")[:120],
                     size=len(datos), sha256=huella, container=contenedor, blob=blob, description=(descripcion or "").strip()[:500] or None,
                     retention_years=anios, uploaded_by=actor, uploaded_at=ahora, verified_at=ahora, verified_ok=True)
        s.add(e)
        s.flush()
        s.add(ContinuityLog(service_slug=slug, at=ahora, actor=actor, kind="evidencia", evidence_id=e.id,
                            text=f"Subió {e.filename} ({tipo}, {anios} años, SHA-256 {huella[:12]}…)."
                                 + (f" {e.description}" if e.description else "")))
        return _json(e)


def listar(slug: Optional[str] = None) -> List[Dict[str, Any]]:
    with db.session_scope() as s:
        q = select(Evidence).order_by(Evidence.uploaded_at.desc(), Evidence.id.desc())
        if slug:
            q = q.where(Evidence.service_slug == slug)
        return [_json(e) for e in s.scalars(q)]


def _pieza(s, evidencia_id: int) -> Evidence:
    e = s.get(Evidence, evidencia_id)
    if e is None:
        raise LookupError(evidencia_id)
    return e


def descargar(evidencia_id: int, credenciales=None):
    with db.session_scope() as s:
        e = _pieza(s, evidencia_id)
        contenedor, blob, nombre, tipo = e.container, e.blob, e.filename, e.content_type
    return almacen(credenciales).leer(contenedor, blob), nombre, tipo


def verificar(evidencia_id: int, actor: str, credenciales=None) -> Dict[str, Any]:
    """Vuelve a leer el archivo y compara su SHA-256 con el registrado; deja el resultado en la bitácora."""
    with db.session_scope() as s:
        e = _pieza(s, evidencia_id)
        contenedor, blob, esperado = e.container, e.blob, e.sha256
    try:
        ok = hashlib.sha256(almacen(credenciales).leer(contenedor, blob)).hexdigest() == esperado
    except NoDisponible as exc:
        if "ya no está" not in str(exc):
            raise
        ok = False
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        e = _pieza(s, evidencia_id)
        e.verified_at, e.verified_ok = ahora, ok
        s.add(ContinuityLog(service_slug=e.service_slug, at=ahora, actor=actor, kind="verificacion", evidence_id=e.id,
                            text=f"Verificó {e.filename}: {'el hash coincide' if ok else 'EL HASH NO COINCIDE o el archivo no está'}."))
        return _json(e)


def estado(credenciales=None) -> Dict[str, Any]:
    a = almacen(credenciales)
    with db.session_scope() as s:
        piezas = list(s.scalars(select(Evidence)))
    return {"immutable": a.inmutable, "account_configured": bool(config.EVIDENCE_ACCOUNT), "policies": a.politicas(),
            "pieces": len(piezas), "bytes": sum(e.size for e in piezas), "failed": sum(1 for e in piezas if e.verified_ok is False)}


# ---------------------------------------------------------------- bitácora

def anotar(slug: Optional[str], tipo: str, texto: str, actor: str) -> Dict[str, Any]:
    if tipo not in ENTRADAS:
        raise Invalida(f"Tipo de entrada {tipo!r}: usa {', '.join(ENTRADAS)}.")
    texto = (texto or "").strip()
    if not texto:
        raise Invalida("La entrada está vacía.")
    with db.session_scope() as s:
        if slug and s.scalar(select(Service.id).where(Service.slug == slug)) is None:
            raise Invalida("No existe ese servicio.")
        fila = ContinuityLog(service_slug=slug, at=datetime.now(timezone.utc), actor=actor, kind=tipo, text=texto[:4000])
        s.add(fila)
        s.flush()
        return _entrada(fila)


def _entrada(f: ContinuityLog) -> Dict[str, Any]:
    return {"id": f.id, "service": f.service_slug, "at": f.at.isoformat(), "actor": f.actor, "kind": f.kind, "text": f.text,
            "evidence_id": f.evidence_id}


def bitacora(slug: Optional[str] = None, limite: int = 200) -> List[Dict[str, Any]]:
    with db.session_scope() as s:
        q = select(ContinuityLog).order_by(ContinuityLog.at.desc(), ContinuityLog.id.desc()).limit(limite)
        if slug:
            q = q.where(ContinuityLog.service_slug == slug)
        return [_entrada(f) for f in s.scalars(q)]
