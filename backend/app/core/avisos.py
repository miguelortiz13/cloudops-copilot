"""
Motor de avisos (fase 2 del plan 10): el único camino por el que la plataforma publica en el canal.

Cada emisor (avisos diarios, k8s-watch, incidentes, reporte mensual, resumen semanal) arma su
mensaje y lo publica aquí con su dominio, tipo, severidad y clave. El motor:

1. filtra por la severidad mínima de su dominio (Plataforma → Ajustes → Avisos) y aplica los
   silencios (los mismos de Operación → Silencios): el campo *alerta* de un silencio también calla un
   tipo de aviso entero (por ejemplo `resumen_semanal` o `atencion_diaria`);
2. descarta un duplicado: la misma clave enviada hace menos de `deduplicar_min`;
3. arma el mensaje del canal (Discord, Slack o Teams; el PDF adjunto solo en Discord) y lo envía;
4. deja cada aviso en el registro (`DATA_DIR/avisos/AAAA-MM.jsonl`), que se ve en Operación → Avisos;
5. lo que sale por el canal general sale también por el canal de cada área que ve ese dominio
   (`NOTIFY_AREA_WEBHOOKS`, fase 8.5): soporte recibe los incidentes; FinOps, los costos; seguridad, los hallazgos.

En modo `registro` (Plataforma → Ajustes → Avisos) envía todo como antes y solo anota lo que
habría silenciado o descartado: así se compara una semana antes de pasar a `activo`.
Corre igual en el API y en los jobs, sin abrir la base.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.core import ajustes, config

DOMINIOS = ("inicio", "activos", "costos", "riesgo", "operacion", "plataforma")
ORDEN = {"info": 0, "media": 1, "alta": 2, "critica": 3}


def _carpeta():
    return config.DATA_DIR / "avisos"


def _anotar(entrada: Dict[str, Any]) -> None:
    # shortcut: un append por línea, sin bloqueo entre procesos (API y jobs rara vez escriben en el mismo segundo);
    # pasar a una tabla si el registro se usa para algo más que mirarlo.
    carpeta = _carpeta()
    carpeta.mkdir(parents=True, exist_ok=True)
    with open(carpeta / f"{entrada['at'][:7]}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entrada, ensure_ascii=False) + "\n")


def registro(dias: int = 30, ahora: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Los avisos de los últimos `dias`, el más reciente primero."""
    ahora = ahora or datetime.now(timezone.utc)
    desde = (ahora - timedelta(days=dias)).isoformat()
    meses = sorted({(ahora - timedelta(days=d)).strftime("%Y-%m") for d in range(0, dias + 1, 28)} | {ahora.strftime("%Y-%m")})
    filas: List[Dict[str, Any]] = []
    for mes in meses:
        try:
            with open(_carpeta() / f"{mes}.jsonl", encoding="utf-8") as f:
                filas += [json.loads(linea) for linea in f if linea.strip()]
        except FileNotFoundError:
            continue
    return sorted((e for e in filas if e["at"] >= desde), key=lambda e: e["at"], reverse=True)


def _duplicado(clave: str, minutos: int, ahora: datetime) -> bool:
    desde = (ahora - timedelta(minutes=minutos)).isoformat()
    return any(e["clave"] == clave and e["enviado"] and e["at"] >= desde for e in registro(1, ahora))


def canales_por_area() -> Dict[str, str]:
    """`NOTIFY_AREA_WEBHOOKS` = {"finops": "https://...", ...}. Un área que no existe o una URL sin https no recibe nada."""
    from app.core.acceso import AREAS

    try:
        datos = json.loads(os.getenv("NOTIFY_AREA_WEBHOOKS", "") or "{}")
    except ValueError:
        print("[avisos] NOTIFY_AREA_WEBHOOKS no es JSON válido: ningún área recibe avisos propios.")
        return {}
    if not isinstance(datos, dict):
        return {}
    return {str(a).lower(): u.strip() for a, u in datos.items()
            if str(a).lower() in AREAS and isinstance(u, str) and u.strip().startswith("https://")}


def areas_para(dominio: str, tipo: str) -> List[str]:
    """Las áreas con canal que ven ese dominio (el reporte mensual, quienes tienen la capacidad de reportes)."""
    from app.core.acceso import AREAS

    if dominio == "inicio":
        return []  # el resumen semanal cruza todos los dominios: queda en el canal general
    return sorted(a for a in canales_por_area()
                  if dominio in AREAS[a][0] or (tipo == "reporte_mensual" and "reportes" in AREAS[a][1]))


def a_las_areas(mensaje: Dict[str, Any], *, dominio: str, tipo: str, severidad: str, clave: str, **kw) -> Dict[str, str]:
    """Publica en el canal de cada área que ve el dominio. Un canal que falla no frena a los demás: queda en el registro."""
    canales, decisiones = canales_por_area(), {}
    for area in areas_para(dominio, tipo):
        try:
            decisiones[area] = _publicar(canales[area], mensaje, dominio=dominio, tipo=tipo, severidad=severidad,
                                         clave=f"{clave}@{area}", area=area, **kw)
        except RuntimeError as exc:
            print(f"[avisos] Falló el canal del área {area}: {str(exc)[:200]}")
            decisiones[area] = "error"
    return decisiones


def publicar(url: str, mensaje: Dict[str, Any], *, dominio: str, tipo: str, severidad: str, clave: str,
             por_area: bool = True, **kw) -> str:
    """
    Publica `mensaje` ({titulo, lineas, enlace}) en el canal general y devuelve la decisión: enviado, silenciado, duplicado.
    Lanza RuntimeError si el canal falla (el emisor decide si reintenta), después de anotarlo. Si salió, va también a
    las áreas que ven el dominio (`por_area=False` cuando el mensaje mezcla dominios y el emisor lo reparte).
    `atributos`: cluster, namespace, alerta y objetos, para los silencios.
    """
    decision = _publicar(url, mensaje, dominio=dominio, tipo=tipo, severidad=severidad, clave=clave, **kw)
    if decision == "enviado" and por_area:
        a_las_areas(mensaje, dominio=dominio, tipo=tipo, severidad=severidad, clave=clave, **kw)
    return decision


def _publicar(url: str, mensaje: Dict[str, Any], *, dominio: str, tipo: str, severidad: str, clave: str,
              color: int = 0xEF4444, atributos: Optional[Dict[str, Any]] = None,
              adjunto: Optional[Tuple[str, bytes, str]] = None, ahora: Optional[datetime] = None, area: Optional[str] = None) -> str:
    from app.collectors import notify

    ahora = ahora or datetime.now(timezone.utc)
    a = ajustes.seccion("avisos")
    activo = a["modo"] == "activo"
    atributos = atributos or {}
    vigentes = ajustes.silencios(ahora)
    silencio = ajustes.silenciado(vigentes, atributos.get("cluster"), atributos.get("namespace"),
                                  atributos.get("alerta"), list(atributos.get("objetos") or [])) if atributos else None
    # Un silencio por tipo de aviso (solo el campo alerta, sin clúster ni objeto) calla ese tipo en todos lados.
    silencio = silencio or ajustes.silenciado([s for s in vigentes if s["alerta"] == tipo and not s["cluster"]
                                               and not s["namespace"] and not s["objeto"]], None, None, tipo, [])
    minimo = a.get(f"minimo_{dominio}", "info")
    if silencio:
        decision = "silenciado"
    elif ORDEN.get(severidad, 0) < ORDEN.get(minimo, 0):
        decision = "filtrado"
    else:
        decision = "duplicado" if _duplicado(clave, a["deduplicar_min"], ahora) else "enviado"
    entrada = {"at": ahora.isoformat(timespec="seconds"), "dominio": dominio, "tipo": tipo, "severidad": severidad,
               "clave": clave[:300], "titulo": str(mensaje.get("titulo", ""))[:250], "enlace": mensaje.get("enlace"),
               "canal": urlparse(url).hostname, "area": area, "modo": a["modo"], "decision": decision,
               "silencio": silencio["id"] if silencio else None, "enviado": False, "error": None}
    if decision != "enviado" and activo:
        _anotar(entrada)
        return decision
    # Enlaces permitidos (plan 11, IA-2): al canal solo salen enlaces del panel, aunque el texto venga del modelo.
    from app.ai.guardas import solo_enlaces_del_panel

    panel = config.FRONTEND_URL
    mensaje = {**mensaje, "titulo": solo_enlaces_del_panel(str(mensaje.get("titulo", "")), panel),
               "lineas": [solo_enlaces_del_panel(str(x), panel) for x in mensaje.get("lineas", [])],
               "enlace": mensaje.get("enlace") if str(mensaje.get("enlace")).startswith(panel + "/") else panel}
    cuerpo = notify.payload(url, mensaje, color=color)
    try:
        if adjunto and (urlparse(url).hostname or "") in ("discord.com", "discordapp.com"):
            nombre, datos, tipo_mime = adjunto
            notify.enviar(url, data={"payload_json": json.dumps(cuerpo)}, files={"files[0]": (nombre, datos, tipo_mime)})
        else:
            notify.enviar(url, json=cuerpo)
    except RuntimeError as exc:
        entrada["error"] = str(exc)[:300]
        _anotar(entrada)
        raise
    entrada["enviado"] = True
    _anotar(entrada)
    return "enviado"
