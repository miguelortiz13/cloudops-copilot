"""
Flujo de solicitudes de infraestructura (fase 9.1, plan 14).

    en_revision ──aprobar──→ aprobada ──(complemento)──→ creando → abierto → fusionado | cerrado
        │  ↑                    └──(especial)── queda aprobada (excepción registrada)
        │  └──reenviar── cambios_pedidos
        ├──pedir cambios──↗
        ├──rechazar──→ rechazada
        └──cancelar──→ cancelada        (error: el PR no se pudo abrir; el administrador reintenta)

- Aprueba **solo un administrador** (ve todo, rol administrador, no con "Ver como") y nunca lo suyo. Lo que pide un
  administrador y lo del entorno `dev` en tier S (los complementos, hasta el tope de costo) se aprueba por política.
- Cada transición y cada comentario es un evento de la línea de tiempo y va a la auditoría.
- Avisa en el canal (dominio plataforma, que también llega al canal del área de plataforma) y en *Mis pendientes*.
"""

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core import config
from app.core.audit import auditar
from app.db import engine as db
from app.db.models import GoldenPathEvent as Evento
from app.db.models import GoldenPathRequest as Solicitud
from app.dominios.activos import golden_paths as gp
from app.dominios.activos import stacks

EN_REVISION, CAMBIOS, APROBADA, RECHAZADA, CANCELADA = "en_revision", "cambios_pedidos", "aprobada", "rechazada", "cancelada"
# Lo que ocupa cupo del proyecto. "creando" deja de contar a los 10 minutos (el proceso murió a medias).
EN_CURSO = (EN_REVISION, CAMBIOS, APROBADA, "abierto")
POLITICA = "política de plataforma"
DEMORA = timedelta(hours=48)  # una solicitud en revisión más que esto sube de urgencia
MAX_USD_ESPECIAL = 1000.0
DIAS_EXCEPCION = 90  # vigencia por defecto de una especial aprobada como excepción (fase 9.6)
# Un stack "vive" (cuenta para nombre, presupuesto y conexiones) desde que se pide hasta su baja.
STACK_VIVO = (*EN_CURSO, "creando", "fusionado", "activo", "incompleta")
CON_PR = ("complemento", "stack", "cambio", "baja")


class NoPermitido(PermissionError):
    pass


class NoExiste(LookupError):
    pass


def es_admin(usuario) -> bool:
    return usuario.acceso.completo and usuario.puede("administrador") and not usuario.viendo_como


def _ve(usuario, f: Solicitud) -> bool:
    return usuario.alcance is None or usuario.alcance.proyecto(f.project) or (usuario.oid and f.requested_oid == usuario.oid)


def _participa(usuario, f: Solicitud) -> bool:
    """Comentar, reenviar o cancelar: el administrador, quien la pidió o el equipo del proyecto."""
    return es_admin(usuario) or (usuario.oid and f.requested_oid == usuario.oid) or gp.puede_pedir(usuario, f.project)


def _evento(s, f: Solicitud, actor: str, evento: str, desde: Optional[str], hasta: Optional[str], comentario: Optional[str], ahora):
    s.add(Evento(request_id=f.id, at=ahora, actor=actor, event=evento, from_status=desde, to_status=hasta,
                 comment=(comentario or "").strip()[:2000] or None))


def _avisar(f: Dict[str, Any], titulo: str, linea: str) -> None:
    url = os.getenv("NOTIFY_WEBHOOK_URL", "").strip()
    if not url:
        return
    from app.core import avisos

    try:
        avisos.publicar(url, {"titulo": titulo, "lineas": [linea], "enlace": f"{config.FRONTEND_URL}/#/activos/pedir/{f['id']}"},
                        dominio="plataforma", tipo="solicitud", severidad="media", clave=f"solicitud:{f['id']}:{f['status']}", color=0x3B82F6)
    except RuntimeError as exc:  # el canal falla: la solicitud sigue, queda en Operación → Avisos
        print(f"[solicitudes] No se pudo avisar de la solicitud {f['id']}: {exc}")


def _etiqueta(f: Solicitud) -> str:
    kind = f.kind or "complemento"
    if kind == "stack":
        return f"Stack {stacks.TIPOS.get(f.path, {}).get('label', f.path)} {f.name}"
    if kind in ("cambio", "baja"):
        return f"{'Cambio en' if kind == 'cambio' else 'Baja de'} el stack {f.name}".replace("de el", "del")
    return f"{gp.CAMINOS[f.path]['label']} {f.name}" if f.path in gp.CAMINOS else f"Especial: {f.name}"


def _validar_stack(usuario, kind: str, tipo: str, proyecto: str, nombre: str, manifiesto: Any, motivo: str, s,
                   padre: Optional[Solicitud] = None, excepto: Optional[int] = None) -> Dict[str, Any]:
    """Manifiesto, costo y guardrails de un stack nuevo o de un cambio; PedidoInvalido con lo que falla."""
    p = gp.proyectos()[proyecto]
    m = stacks.validar(tipo, p, manifiesto)
    g = stacks.generar(tipo, proyecto, nombre, m, None, usuario.actor)
    if not g["ok"]:
        raise gp.PedidoInvalido("No cumple: " + "; ".join(f"{x['label']} ({x['detail']})" for x in g["guardrails"] if not x["ok"]))
    if m["tier"] == "L" and len(motivo.strip()) < gp.MOTIVO_MINIMO_L:
        raise gp.PedidoInvalido(f"El tier L se justifica: explica en al menos {gp.MOTIVO_MINIMO_L} caracteres por qué no alcanza el M.")
    vivos = [x for x in s.scalars(select(Solicitud).where(Solicitud.project == proyecto, Solicitud.kind == "stack",
                                                          Solicitud.status.in_(STACK_VIVO))) if x.id != excepto]
    if kind == "stack" and any(x.name == nombre for x in vivos):
        raise gp.PedidoInvalido(f"Ya hay un stack {nombre} en {proyecto}: pide un cambio sobre él.")
    if kind == "cambio":
        if m == json.loads(padre.manifest):
            raise gp.PedidoInvalido("El cambio no cambia nada del manifiesto.")
    # Presupuesto del equipo (fase 9, guardrails): lo estimado de sus stacks vivos más lo pedido.
    tope = p.get("budget_usd")
    if tope:
        usado = sum(x.cost_usd for x in vivos if padre is None or x.id != padre.id)
        if usado + g["cost_usd"] > tope:
            raise gp.PedidoInvalido(f"Supera el presupuesto mensual de {proyecto}: {usado:.0f} + {g['cost_usd']:.0f} > {tope:.0f} USD.")
    return {"manifest": m, "cost": g["cost_usd"]}


def _padre(s, id_: Optional[int], proyecto: str, estados: tuple) -> Solicitud:
    padre = s.get(Solicitud, id_) if id_ else None
    if padre is None or padre.kind != "stack" or padre.project != proyecto:
        raise gp.PedidoInvalido("Indica el stack del proyecto sobre el que va la solicitud.")
    if padre.status not in estados:
        raise gp.PedidoInvalido(f"El stack {padre.name} está {padre.status.replace('_', ' ')}.")
    otra = s.scalar(select(Solicitud.id).where(Solicitud.parent_id == padre.id, Solicitud.status.in_((*EN_CURSO, "creando"))))
    if otra:
        raise gp.PedidoInvalido(f"El stack {padre.name} ya tiene la solicitud #{otra} en curso.")
    return padre


def _validar_complemento(usuario, camino: str, proyecto: str, nombre: str, gb: Optional[int], s, excepto: Optional[int] = None,
                         nivel: str = "S", conexion: Optional[str] = None, motivo: str = "") -> float:
    previa = gp.generar(camino, proyecto, nombre, gb, None, usuario.actor, nivel, conexion)
    if not previa["ok"]:
        raise gp.PedidoInvalido("No cumple: " + "; ".join(f"{x['label']} ({x['detail']})" for x in previa["guardrails"] if not x["ok"]))
    if nivel == "L" and len(motivo.strip()) < gp.MOTIVO_MINIMO_L:
        raise gp.PedidoInvalido(f"El nivel L se justifica: explica en al menos {gp.MOTIVO_MINIMO_L} caracteres por qué no alcanza el M.")
    _validar_cupo(s, proyecto, nombre, excepto, camino)
    return previa["cost_usd"]


def auto_aprobable(usuario, entorno: str, nivel: str, costo: float) -> bool:
    """Política: lo pide un administrador, o es dev en nivel S dentro del tope de costo."""
    return es_admin(usuario) or (entorno == "dev" and nivel == "S" and costo <= gp.MAX_USD)


def previsualizar(usuario, camino: str, proyecto: str, nombre: str, gb: Optional[int], nivel: str, conexion: Optional[str]) -> Dict[str, Any]:
    """La vista del asistente: lo generado más el cupo del proyecto y quién lo aprobaría, para validar antes de enviar."""
    g = gp.generar(camino, proyecto, nombre, gb, None, usuario.actor, nivel, conexion)
    try:
        with db.session_scope() as s:
            _validar_cupo(s, proyecto, nombre, None, camino)
        g["guardrails"].append({"label": "Nombre y cupo del proyecto", "ok": True, "detail": f"Libre; hasta {gp.MAX_EN_CURSO} solicitudes en curso"})
    except gp.PedidoInvalido as exc:
        g["guardrails"].append({"label": "Nombre y cupo del proyecto", "ok": False, "detail": str(exc)})
    g["ok"] = all(x["ok"] for x in g["guardrails"])
    auto = auto_aprobable(usuario, gp.proyectos()[proyecto]["environment"], nivel, g["cost_usd"])
    g["approval"] = {"auto": auto, "detail": "Se aprueba sola y el PR se abre al enviar" if auto
                     else "La revisa plataforma; te avisamos al decidir" + (" (nivel L: justifícalo en el motivo)" if nivel == "L" else "")}
    return g


def previsualizar_stack(usuario, tipo: str, proyecto: str, nombre: str, manifiesto: Any, padre_id: Optional[int] = None) -> Dict[str, Any]:
    """La vista previa de un stack nuevo o de un cambio (con su diff y delta de costo). No escribe nada."""
    p = gp.proyectos().get(proyecto)
    if p is None:
        raise gp.PedidoInvalido("Ese proyecto no tiene golden paths.")
    antes = None
    if padre_id:
        with db.session_scope() as s:
            padre = s.get(Solicitud, padre_id)
            if padre is None or padre.kind != "stack" or padre.project != proyecto:
                raise gp.PedidoInvalido("Indica el stack del proyecto sobre el que va el cambio.")
            tipo, nombre, antes, costo_antes = padre.path, padre.name, json.loads(padre.manifest), padre.cost_usd
    m = stacks.validar(tipo, p, manifiesto)
    g = stacks.generar(tipo, proyecto, nombre, m, padre_id, usuario.actor)
    auto = es_admin(usuario) or auto_aprobable(usuario, p["environment"], m["tier"], g["cost_usd"])
    g["approval"] = {"auto": auto, "detail": "se aprueba sola y abre el PR" if auto else "la revisa un administrador antes del PR"}
    if antes is not None:
        g["diff"], g["cost_delta"] = stacks.diferencias(antes, m), round(g["cost_usd"] - costo_antes, 2)
    return g


def _validar_cupo(s, proyecto: str, nombre: str, excepto: Optional[int], camino: Optional[str] = None) -> None:
    ahora = datetime.now(timezone.utc)
    vivas = [x for x in s.scalars(select(Solicitud).where(Solicitud.project == proyecto, Solicitud.status.in_((*EN_CURSO, "creando"))))
             if x.id != excepto and (x.status != "creando" or gp._utc(x.created_at) > ahora - timedelta(minutes=10))]
    if any(x.name == nombre and (camino is None or x.path == camino) for x in vivas):
        raise gp.PedidoInvalido("Ya hay una solicitud en curso con ese nombre.")
    if len(vivas) >= gp.MAX_EN_CURSO:
        raise gp.PedidoInvalido(f"El proyecto ya tiene {gp.MAX_EN_CURSO} solicitudes en curso: espera a que se resuelvan.")


def crear(usuario, tipo: str, proyecto: str, nombre: str, motivo: str, camino: Optional[str] = None, gb: Optional[int] = None,
          costo: Optional[float] = None, nivel: str = "S", conexion: Optional[str] = None, manifiesto: Any = None,
          padre_id: Optional[int] = None) -> Dict[str, Any]:
    """Registra la solicitud en revisión, o la aprueba por política y abre el PR."""
    p, ahora = gp.proyectos().get(proyecto), datetime.now(timezone.utc)
    if p is None:
        raise gp.PedidoInvalido("Ese proyecto no tiene golden paths.")
    manifest, padre_id_, vence = None, None, None
    with db.session_scope() as s:
        if tipo == "stack":
            if camino not in stacks.TIPOS:
                raise gp.PedidoInvalido("Ese tipo de stack no existe.")
            v = _validar_stack(usuario, "stack", camino, proyecto, nombre, manifiesto, motivo, s)
            _validar_cupo(s, proyecto, nombre, None, camino)
            manifest, costo, nivel, conexion, gb = v["manifest"], v["cost"], v["manifest"]["tier"], None, None
        elif tipo == "cambio":
            padre = _padre(s, padre_id, proyecto, ("fusionado", "activo"))
            camino, nombre = padre.path, padre.name
            v = _validar_stack(usuario, "cambio", camino, proyecto, nombre, manifiesto, motivo, s, padre=padre)
            manifest, costo, nivel, conexion, gb, padre_id_ = v["manifest"], v["cost"], v["manifest"]["tier"], None, None, padre.id
        elif tipo == "baja":
            padre = _padre(s, padre_id, proyecto, ("fusionado", "activo", "incompleta"))
            camino, nombre, costo, nivel, conexion, gb, padre_id_ = padre.path, padre.name, 0.0, None, None, None, padre.id
        elif tipo == "complemento":
            costo = _validar_complemento(usuario, camino or "", proyecto, nombre, gb, s, nivel=nivel, conexion=conexion, motivo=motivo)
        elif tipo == "especial":
            if not re.fullmatch(r"[a-z][a-z0-9-]{2,29}", nombre):
                raise gp.PedidoInvalido("El nombre lleva de 3 a 30 minúsculas, números o guiones, y empieza por letra.")
            if costo is None or not 0 <= costo <= MAX_USD_ESPECIAL:
                raise gp.PedidoInvalido(f"Indica el costo mensual estimado (0 a {MAX_USD_ESPECIAL:.0f} USD).")
            _validar_cupo(s, proyecto, nombre, None)
            camino, gb, nivel, conexion = "especial", None, None, None
        else:
            raise gp.PedidoInvalido("Ese tipo de solicitud no existe.")
        f = Solicitud(kind=tipo, path=camino, project=proyecto, name=nombre, size_gb=gb if camino == "almacenamiento" else None,
                      tier=nivel, connection=conexion or None, reason=motivo, status=EN_REVISION, parent_id=padre_id_,
                      manifest=json.dumps(manifest) if manifest else None,
                      expires_on=date.fromisoformat(manifest["expires_on"]) if manifest and manifest.get("expires_on") else vence, requested_by=usuario.actor, requested_oid=usuario.oid or None, repo=p["repo"],
                      created_at=ahora, updated_at=ahora, cost_usd=round(float(costo), 2))
        s.add(f)
        s.flush()
        _evento(s, f, usuario.actor, "creada", None, EN_REVISION, motivo, ahora)
        id_ = f.id
    auditar(usuario, "solicitud.crear", str(id_), {"tipo": tipo, "proyecto": proyecto, "nombre": nombre, "camino": camino, "nivel": nivel,
                                                       "conexion": conexion, "motivo": motivo})
    # Política: lo que pide un administrador (nadie más aprueba) y los complementos de dev dentro del tope de costo.
    if es_admin(usuario):
        return _aprobar(id_, POLITICA, "Lo pidió un administrador.", auto=True)
    if tipo in ("complemento", "stack", "cambio") and auto_aprobable(usuario, p["environment"], nivel, costo):
        return _aprobar(id_, POLITICA, "Entorno dev en nivel S dentro del tope de costo.", auto=True)
    r = detalle(id_)
    _avisar(r, f"Solicitud #{id_} espera tu revisión", f"{usuario.actor} pide {r['label']} en {proyecto} (≈ {r['cost_usd']:.2f} USD/mes).")
    return r


def _transicion(id_: int, actor: str, evento: str, desde: tuple, hasta: str, comentario: Optional[str], **cambios) -> str:
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        f = s.get(Solicitud, id_)
        if f is None:
            raise NoExiste()
        if f.status not in desde:
            raise gp.PedidoInvalido(f"La solicitud está {f.status.replace('_', ' ')}.")
        anterior = f.status
        f.status, f.updated_at = hasta, ahora
        for k, v in cambios.items():
            setattr(f, k, v)
        _evento(s, f, actor, evento, anterior, hasta, comentario, ahora)
        return anterior


def _aprobar(id_: int, actor: str, comentario: Optional[str], auto: bool = False, hasta: Optional[date] = None) -> Dict[str, Any]:
    ahora = datetime.now(timezone.utc)
    extra = {}
    if _cargar_sin_alcance(id_).kind == "especial":  # fase 9.6: la excepción vence
        extra["expires_on"] = hasta or (ahora.date() + timedelta(days=DIAS_EXCEPCION))
    _transicion(id_, actor, "aprobada", (EN_REVISION,), APROBADA, comentario, decided_by=actor, decided_at=ahora, auto_approved=auto, **extra)
    r = detalle(id_)
    if r["kind"] in CON_PR:
        if not gp.cliente(gp.proyectos()[r["project"]]["repo"]).configurado():
            _registrar(id_, POLITICA, "error", "La GitHub App no está configurada: el PR se abre al reintentar.")
            return detalle(id_)
        abierto = gp.abrir(id_)
        _registrar(id_, POLITICA, "pr_abierto" if abierto["status"] == "abierto" else "error",
                   abierto["pr_url"] or abierto["error"], desde=APROBADA, hasta=abierto["status"])
        r = detalle(id_)
        _avisar(r, f"Solicitud #{id_}: " + ("PR abierto" if r["status"] == "abierto" else "no se pudo abrir el PR"), r["pr_url"] or r["error"] or "")
    return r


def _registrar(id_: int, actor: str, evento: str, comentario: Optional[str], desde: Optional[str] = None, hasta: Optional[str] = None) -> None:
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        f = s.get(Solicitud, id_)
        if evento == "error" and hasta is None:
            f.status, f.error, hasta, desde = "error", comentario, "error", f.status
        _evento(s, f, actor, evento, desde, hasta, comentario, ahora)


def _cargar_sin_alcance(id_: int) -> Solicitud:
    with db.session_scope() as s:
        f = s.get(Solicitud, id_)
        if f is None:
            raise NoExiste()
        s.expunge(f)
        return f


def _cargar(id_: int, usuario) -> Solicitud:
    with db.session_scope() as s:
        f = s.get(Solicitud, id_)
        if f is None or not _ve(usuario, f):
            raise NoExiste()
        s.expunge(f)
        return f


def decidir(id_: int, usuario, accion: str, comentario: Optional[str], hasta: Optional[date] = None) -> Dict[str, Any]:
    """aprobar, rechazar, cambios o reintentar: solo un administrador, y nunca sobre lo suyo."""
    f = _cargar(id_, usuario)
    if not es_admin(usuario):
        raise NoPermitido("Decide un administrador.")
    if accion != "reintentar" and f.requested_by.lower() == usuario.actor.lower():
        raise NoPermitido("No decides sobre tu propia solicitud.")
    if accion in ("rechazar", "cambios") and not (comentario or "").strip():
        raise gp.PedidoInvalido("Explica el motivo en el comentario.")
    if hasta is not None and (f.kind != "especial" or not datetime.now(timezone.utc).date() < hasta <= datetime.now(timezone.utc).date() + timedelta(days=365)):
        raise gp.PedidoInvalido("El vencimiento es de una especial y va de mañana a un año.")
    if accion == "aprobar":
        r = _aprobar(id_, usuario.actor, comentario, hasta=hasta)
    elif accion == "reintentar":
        if f.status != "error":
            raise gp.PedidoInvalido("Solo se reintenta una solicitud con error.")
        _transicion(id_, usuario.actor, "reintento", ("error",), APROBADA, comentario)
        r = detalle(id_)
        if r["kind"] in CON_PR:
            abierto = gp.abrir(id_)
            _registrar(id_, POLITICA, "pr_abierto" if abierto["status"] == "abierto" else "error",
                       abierto["pr_url"] or abierto["error"], desde=APROBADA, hasta=abierto["status"])
            r = detalle(id_)
    else:
        hasta = RECHAZADA if accion == "rechazar" else CAMBIOS
        _transicion(id_, usuario.actor, hasta, (EN_REVISION,), hasta, comentario, decided_by=usuario.actor, decided_at=datetime.now(timezone.utc))
        r = detalle(id_)
        _avisar(r, f"Solicitud #{id_}: {'rechazada' if accion == 'rechazar' else 'plataforma pide cambios'}", comentario or "")
    auditar(usuario, f"solicitud.{accion}", str(id_), {"proyecto": f.project, "solicitante": f.requested_by, "comentario": comentario})
    return r


def reenviar(id_: int, usuario, comentario: Optional[str], nombre: Optional[str] = None, gb: Optional[int] = None,
             motivo: Optional[str] = None, costo: Optional[float] = None, manifiesto: Any = None) -> Dict[str, Any]:
    """Quien pidió (o su equipo) corrige lo que plataforma pidió y la vuelve a revisión."""
    f = _cargar(id_, usuario)
    if not _participa(usuario, f):
        raise NoPermitido("Solo quien la pidió o su equipo puede reenviarla.")
    if f.status != CAMBIOS:
        raise gp.PedidoInvalido("Solo se reenvía una solicitud a la que se le pidieron cambios.")
    nombre, motivo = nombre or f.name, (motivo or f.reason).strip()
    extra: Dict[str, Any] = {}
    with db.session_scope() as s:
        if f.kind in ("stack", "cambio"):
            nombre = f.name if f.kind == "cambio" else nombre
            padre = s.get(Solicitud, f.parent_id) if f.parent_id else None
            v = _validar_stack(usuario, f.kind, f.path, f.project, nombre, manifiesto if manifiesto is not None else json.loads(f.manifest),
                               motivo, s, padre=padre, excepto=id_)
            costo = v["cost"]
            extra = {"manifest": json.dumps(v["manifest"]), "tier": v["manifest"]["tier"],
                     "expires_on": date.fromisoformat(v["manifest"]["expires_on"]) if v["manifest"].get("expires_on") else None}
        elif f.kind == "baja":
            costo = 0.0
        elif f.kind == "complemento":
            costo = _validar_complemento(usuario, f.path, f.project, nombre, gb if gb is not None else f.size_gb, s, excepto=id_,
                                         nivel=f.tier or "S", conexion=f.connection, motivo=motivo)
        else:
            costo = f.cost_usd if costo is None else costo
            if not 0 <= costo <= MAX_USD_ESPECIAL:
                raise gp.PedidoInvalido(f"El costo va de 0 a {MAX_USD_ESPECIAL:.0f} USD.")
    _transicion(id_, usuario.actor, "reenviada", (CAMBIOS,), EN_REVISION, comentario, name=nombre, reason=motivo,
                size_gb=(gb if gb is not None else f.size_gb) if f.path == "almacenamiento" else None, cost_usd=round(float(costo), 2), **extra)
    auditar(usuario, "solicitud.reenviar", str(id_), {"comentario": comentario})
    r = detalle(id_)
    _avisar(r, f"Solicitud #{id_} corregida: espera tu revisión", f"{usuario.actor}: {comentario or 'sin comentario'}")
    return r


def vincular(id_: int, usuario, numero: int, ruta: str) -> Dict[str, Any]:
    """
    Fase 9.6: el equipo escribe el Terraform de una especial aprobada y vincula su PR; el check `cloudops/guardrails` lo marca
    *fuera de catálogo* mientras la excepción esté vigente, y en rojo al vencer.
    """
    f = _cargar(id_, usuario)
    if not _participa(usuario, f):
        raise NoPermitido("Solo quien la pidió o su equipo vincula el PR.")
    if f.kind != "especial" or f.status != APROBADA:
        raise gp.PedidoInvalido("Se vincula el PR de una especial aprobada.")
    if not (0 < numero < 10_000_000) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}\.tf", ruta) or ".." in ruta or ruta.startswith("/"):
        raise gp.PedidoInvalido("Indica el número del PR y la ruta del archivo .tf dentro del repositorio.")
    url = f"https://github.com/{f.repo}/pull/{numero}" if f.repo.count("/") == 1 else None
    _transicion(id_, usuario.actor, "pr_vinculado", (APROBADA,), "abierto", f"PR #{numero}, {ruta}", pr_number=numero, pr_url=url,
                file_path=ruta, checked_sha=None)
    auditar(usuario, "solicitud.vincular", str(id_), {"pr": numero, "archivo": ruta})
    return detalle(id_)


def baja_por_politica(stack_id: int, motivo: str) -> Dict[str, Any]:
    """La baja de un ambiente efímero vencido (fase 9.5 y 8.3): la pide y la aprueba la política, y abre su PR."""
    ahora = datetime.now(timezone.utc)
    with db.session_scope() as s:
        padre = s.get(Solicitud, stack_id)
        f = Solicitud(kind="baja", path=padre.path, project=padre.project, name=padre.name, reason=motivo, status=EN_REVISION,
                      requested_by=POLITICA, repo=padre.repo, created_at=ahora, updated_at=ahora, cost_usd=0.0, parent_id=padre.id)
        s.add(f)
        s.flush()
        _evento(s, f, POLITICA, "creada", None, EN_REVISION, motivo, ahora)
        id_ = f.id
    return _aprobar(id_, POLITICA, motivo, auto=True)


def cancelar(id_: int, usuario, comentario: Optional[str]) -> Dict[str, Any]:
    f = _cargar(id_, usuario)
    if not _participa(usuario, f):
        raise NoPermitido("Solo quien la pidió, su equipo o un administrador puede cancelarla.")
    _transicion(id_, usuario.actor, "cancelada", (EN_REVISION, CAMBIOS, "error"), CANCELADA, comentario)
    auditar(usuario, "solicitud.cancelar", str(id_), {"comentario": comentario})
    return detalle(id_)


def comentar(id_: int, usuario, texto: str) -> Dict[str, Any]:
    f = _cargar(id_, usuario)
    if not _participa(usuario, f):
        raise NoPermitido("Comentan el administrador, quien la pidió y su equipo.")
    with db.session_scope() as s:
        _evento(s, s.get(Solicitud, id_), usuario.actor, "comentario", None, None, texto, datetime.now(timezone.utc))
    auditar(usuario, "solicitud.comentar", str(id_))
    r = detalle(id_)
    if not es_admin(usuario):
        _avisar({**r, "status": f"comentario-{len(r['events'])}"}, f"Solicitud #{id_}: comentario de {usuario.actor}", texto[:300])
    return r


def detalle(id_: int, usuario=None) -> Dict[str, Any]:
    with db.session_scope() as s:
        f = s.get(Solicitud, id_)
        if f is None or (usuario is not None and not _ve(usuario, f)):
            raise NoExiste()
        eventos = s.scalars(select(Evento).where(Evento.request_id == id_).order_by(Evento.at, Evento.id)).all()
        r = {**gp._publica(f), "label": _etiqueta(f),
             "events": [{"at": gp._utc(e.at).isoformat(), "actor": e.actor, "event": e.event, "from": e.from_status, "to": e.to_status,
                         "comment": e.comment} for e in eventos]}
    if r["kind"] in ("complemento", "stack", "cambio") and r["project"] in gp.proyectos():
        try:
            g = gp.de_solicitud(f)
            r["resources"], r["usage"] = g["resources"], g["usage"]
        except gp.PedidoInvalido:  # el proyecto cambió de configuración: se ve igual, sin la guía
            pass
    if r["kind"] in ("cambio", "baja") and r["parent_id"]:
        with db.session_scope() as s:
            padre = s.get(Solicitud, r["parent_id"])
            antes = json.loads(padre.manifest) if padre and padre.manifest else {}
            r["parent"] = {"id": padre.id, "name": padre.name, "status": padre.status, "cost_usd": padre.cost_usd} if padre else None
        if r["kind"] == "cambio" and padre:
            r["diff"] = stacks.diferencias(antes, r["manifest"])
            r["cost_delta"] = round(r["cost_usd"] - padre.cost_usd, 2)
    if usuario is not None:
        mia = bool(usuario.oid) and r.get("requested_by", "").lower() == usuario.actor.lower()
        r["can"] = {"decide": es_admin(usuario) and r["status"] == EN_REVISION and not mia,
                    "retry": es_admin(usuario) and r["status"] == "error",
                    "resubmit": r["status"] == CAMBIOS and _participa(usuario, f),
                    "cancel": r["status"] in (EN_REVISION, CAMBIOS, "error") and _participa(usuario, f),
                    "comment": bool(_participa(usuario, f)),
                    # Fase 9.3-9.6: sobre un stack vivo, pedir un cambio o su baja; en una especial aprobada, vincular el PR.
                    "change": r["kind"] == "stack" and r["status"] in ("fusionado", "activo") and _participa(usuario, f),
                    "remove": r["kind"] == "stack" and r["status"] in ("fusionado", "activo", "incompleta") and _participa(usuario, f),
                    "link": r["kind"] == "especial" and r["status"] == APROBADA and _participa(usuario, f)}
    return r


def pendientes(usuario) -> List[Dict[str, Any]]:
    """*Mis pendientes*: al administrador, lo que espera su revisión o falló; al equipo, lo que le pidieron corregir."""
    if not db.is_configured() or usuario.viendo_como:
        return []
    ahora, items = datetime.now(timezone.utc), []
    with db.session_scope() as s:
        filas = list(s.scalars(select(Solicitud).where(Solicitud.status.in_((EN_REVISION, CAMBIOS, "error")))))
        for f in filas:
            enlace, cuando = f"#/activos/pedir/{f.id}", gp._utc(f.updated_at)
            if es_admin(usuario) and f.status == EN_REVISION and f.requested_by.lower() != usuario.actor.lower():
                items.append({"type": "solicitud", "title": f"Solicitud #{f.id}: {_etiqueta(f)} en {f.project}",
                              "why": f"La pide {f.requested_by}: espera tu revisión" + (" hace más de 2 días" if ahora - cuando > DEMORA else ""),
                              "urgency": 3 if ahora - cuando > DEMORA else 2, "link": enlace, "when": cuando.isoformat(), "detail": f.reason[:400]})
            elif es_admin(usuario) and f.status == "error":
                items.append({"type": "solicitud", "title": f"Solicitud #{f.id}: no se pudo abrir el PR", "why": (f.error or "")[:200],
                              "urgency": 2, "link": enlace, "when": cuando.isoformat(), "detail": None})
            elif f.status == CAMBIOS and not es_admin(usuario) and _participa(usuario, f):
                ultimo = s.scalars(select(Evento).where(Evento.request_id == f.id, Evento.event == CAMBIOS).order_by(Evento.id.desc())).first()
                items.append({"type": "solicitud", "title": f"Solicitud #{f.id}: plataforma pide cambios",
                              "why": (ultimo.comment if ultimo else "")[:200], "urgency": 2, "link": enlace, "when": cuando.isoformat(),
                              "detail": None})
    return items
