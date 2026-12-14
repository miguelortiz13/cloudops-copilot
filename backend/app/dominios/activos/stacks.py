"""
Stacks (fase 9, plan 14): un servicio completo en una sola solicitud, descrito por un **manifiesto** validado.

- El manifiesto es el contrato: tier, apps, base, storage (contenedores y colas), jobs y, en un ambiente efímero, su
  vencimiento. El código del PR es una llamada al módulo `stack-<tipo>` de terraform-modules-iac con esos valores.
- **Stack nuevo** crea `infra/terraform/stack_<nombre>.tf`; un **cambio** reemplaza ese archivo (el administrador ve el
  *diff* del manifiesto y del costo); una **baja** lo quita. El destroy lo hace el pipeline del proyecto.
- **Verificación** (`verificar`, en cada recolección): tras fusionar, el inventario busca la tag `StackRequest`. Con
  recursos, el stack queda *activo* y entra al catálogo de servicios; sin ellos a las 48 h, *incompleto*. A los 30 días
  de activo se guarda el costo real para compararlo con el estimado. Un ambiente efímero vencido recibe su baja sola.
"""

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.dominios.activos import golden_paths as gp

TIPOS: Dict[str, Dict[str, Any]] = {
    "web-api": {"label": "API web", "modulo": "stack-web-api",
                "description": "Container Apps con su identidad, Key Vault, logs y presupuesto. Base, storage, colas y jobs opcionales."},
    "worker": {"label": "Worker", "modulo": "stack-worker",
               "description": "Jobs programados con storage y una cola, identidad, Key Vault, logs y presupuesto. Sin endpoint."},
    "web-completa": {"label": "Web completa", "modulo": "stack-web-completa",
                     "description": "Frontend en Static Web App con el API web detrás, todo conectado."},
}
# Tabla fija de costo (USD/mes, precios de lista aproximados) por componente y tier; S ≈ 0 con el cupo gratuito.
# shortcut: tabla en el código; pasarla a Plataforma → Ajustes si plataforma necesita cambiar precios.
COSTO = {
    "app": {"S": 0.0, "M": 40.0, "L": 155.0}, "job": {"S": 0.0, "M": 5.0, "L": 15.0}, "sql": {"S": 0.0, "M": 20.0, "L": 80.0},
    "storage": {"S": 1.0, "M": 2.0, "L": 5.0}, "base": {"S": 0.1, "M": 5.0, "L": 20.0}, "web": {"S": 0.0, "M": 9.0, "L": 9.0},
}
PRESUPUESTO = {"S": 10, "M": 100, "L": 400}  # lo que crea el módulo en cada stack
MAX_EFIMERO_DIAS = 14
NOMBRE = re.compile(r"[a-z][a-z0-9]{1,9}")
CRON = re.compile(r"(\S+\s+){4}\S+")


def archivo(nombre: str) -> str:
    return f"{gp.CARPETA}/stack_{nombre}.tf"


def validar(tipo: str, p: Dict[str, Any], m: Any, hoy: Optional[date] = None) -> Dict[str, Any]:
    """El manifiesto limpio o PedidoInvalido con lo que falla. Solo campos conocidos: lo demás se rechaza."""
    if tipo not in TIPOS:
        raise gp.PedidoInvalido("Ese tipo de stack no existe.")
    if not isinstance(m, dict) or set(m) - {"tier", "apps", "sql", "storage", "jobs", "expires_on"}:
        raise gp.PedidoInvalido("El manifiesto lleva tier, apps, sql, storage, jobs y expires_on.")
    tier = m.get("tier", "S")
    if tier not in gp.niveles_de(p):
        raise gp.PedidoInvalido(f"En {p['environment']} se piden los tiers {', '.join(gp.niveles_de(p))}.")
    apps = list(dict.fromkeys(m.get("apps") or ([] if tipo == "worker" else ["api"])))
    jobs = m.get("jobs") or {}
    if tipo == "worker" and apps:
        raise gp.PedidoInvalido("Un worker no tiene apps con endpoint.")
    if tipo != "worker" and not 1 <= len(apps) <= 5:
        raise gp.PedidoInvalido("De 1 a 5 apps.")
    if tipo == "worker" and not jobs:
        raise gp.PedidoInvalido("Un worker tiene al menos un job.")
    if not isinstance(jobs, dict) or len(jobs) > 5 or tipo == "web-completa" and jobs:
        raise gp.PedidoInvalido("Hasta 5 jobs (el stack web-completa no los lleva).")
    for n in [*apps, *jobs]:
        if not isinstance(n, str) or not NOMBRE.fullmatch(n):
            raise gp.PedidoInvalido(f"Nombre inválido: {str(n)[:20]!r} (2 a 10 minúsculas o números).")
    for n, cron in jobs.items():
        if not isinstance(cron, str) or not CRON.fullmatch(cron.strip()) or not re.fullmatch(r"[0-9*/,\- ]+", cron):
            raise gp.PedidoInvalido(f"El job {n} necesita un cron de cinco campos (p. ej. 0 3 * * *).")
    st = m.get("storage")
    if st is not None:
        if not isinstance(st, dict) or set(st) - {"containers", "queues"}:
            raise gp.PedidoInvalido("storage lleva containers y queues.")
        for n in [*(st.get("containers") or []), *(st.get("queues") or [])]:
            if not isinstance(n, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,30}", n):
                raise gp.PedidoInvalido(f"Nombre de contenedor o cola inválido: {str(n)[:30]!r}.")
        st = {"containers": sorted(set(st.get("containers") or [])), "queues": sorted(set(st.get("queues") or []))}
    elif tipo == "worker":
        st = {"containers": [], "queues": ["trabajos"]}
    vence = m.get("expires_on")
    if vence is not None:
        hoy = hoy or datetime.now(timezone.utc).date()
        try:
            dia = date.fromisoformat(str(vence))
        except ValueError:
            raise gp.PedidoInvalido("expires_on va como AAAA-MM-DD.")
        if p["environment"] not in ("dev", "lab") or tier != "S":
            raise gp.PedidoInvalido("Un ambiente efímero es de dev o lab y en tier S.")
        if not hoy < dia <= hoy + timedelta(days=MAX_EFIMERO_DIAS):
            raise gp.PedidoInvalido(f"Un ambiente efímero vence entre mañana y {MAX_EFIMERO_DIAS} días.")
        vence = dia.isoformat()
    return {"tier": tier, "apps": apps, "sql": bool(m.get("sql")), "storage": st, "jobs": {k: jobs[k].strip() for k in sorted(jobs)},
            **({"expires_on": vence} if vence else {})}


def costo(tipo: str, m: Dict[str, Any]) -> float:
    t = m["tier"]
    return round(COSTO["base"][t] + len(m["apps"]) * COSTO["app"][t] + len(m["jobs"]) * COSTO["job"][t]
                 + (COSTO["sql"][t] if m["sql"] else 0) + (COSTO["storage"][t] if m["storage"] else 0)
                 + (COSTO["web"][t] if tipo == "web-completa" else 0), 2)


def _hcl(v: Any) -> str:
    """Valor HCL de un manifiesto ya validado (solo nombres seguros, cron y booleanos)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(_hcl(x) for x in v) + "]"
    return json.dumps(v)


def generar(tipo: str, proyecto: str, nombre: str, m: Dict[str, Any], numero: Optional[int], solicitante: str) -> Dict[str, Any]:
    """Archivo, código, recursos, costo y guardrails de un stack. `m` es un manifiesto validado."""
    p = gp.proyectos()[proyecto]
    if not NOMBRE.fullmatch(nombre) or len(nombre) < 3:
        raise gp.PedidoInvalido("El nombre lleva de 3 a 10 letras minúsculas o números, y empieza por letra.")
    correo = solicitante if p["private"] and re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+", solicitante) else None
    lineas = [
        f"# Solicitud {numero or '(sin número)'} de CloudOps Copilot: stack {tipo} {nombre}, tier {m['tier']}.",
        "# Los valores salen del manifiesto aprobado: cámbialos con una solicitud de cambio, no a mano.",
        f'module "stack_{nombre}" {{',
        f'  source = "{gp.MODULOS}/{TIPOS[tipo]["modulo"]}?ref={gp.VERSION}"', "",
        f'  project     = "{proyecto}"', f'  environment = "{p["environment"]}"', f'  location    = "{p["location"]}"',
        f'  name        = "{nombre}"', f'  tier        = "{m["tier"]}"',
        f"  owner       = {json.dumps(correo) if correo else 'var.owner'}", f'  repository  = "{p["repo"]}"',
        f'  request_id  = "{numero}"' if numero else "  request_id  = null",
    ]
    if p.get("container_app_environment"):  # adopción: el stack usa el entorno que el proyecto ya tiene
        lineas.append(f"\n  container_app_environment_id = {p['container_app_environment']}")
    grupo = []  # con el formato de `terraform fmt`: los `=` alineados
    if tipo != "worker":
        grupo.append(("apps", f"{{ {', '.join(f'{a} = {{}}' for a in m['apps'])} }}"))
    if m["sql"]:
        grupo.append(("sql", "true"))
    if m["storage"]:
        grupo.append(("storage", f"{{ containers = {_hcl(m['storage']['containers'])}, queues = {_hcl(m['storage']['queues'])} }}"))
    if m["jobs"]:
        grupo.append(("jobs", f"{{ {', '.join(f'{k} = {{ cron = {json.dumps(v)} }}' for k, v in m['jobs'].items())} }}"))
    if m.get("expires_on"):
        grupo.append(("expires_on", f'"{m["expires_on"]}"'))
    if grupo:
        ancho = max(len(k) for k, _ in grupo)
        lineas += [""] + [f"  {k.ljust(ancho)} = {v}" for k, v in grupo]
    lineas.append("}\n")
    lineas.append(f'output "stack_{nombre}" {{\n  description = "Salidas del stack {nombre}."\n  value       = module.stack_{nombre}\n}}\n')
    usd = costo(tipo, m)
    recursos = [{"tipo": "Grupo de recursos, logs y presupuesto", "detalle": f"Presupuesto de USD {PRESUPUESTO[m['tier']]} con alertas"},
                {"tipo": "Identidad y Key Vault", "detalle": "La identidad del stack lee la bóveda y entra a la base y al storage sin claves"}]
    recursos += [{"tipo": "Container App", "detalle": f"{a}, tier {m['tier']}"} for a in m["apps"]]
    recursos += [{"tipo": "Job programado", "detalle": f"{k}: {v}"} for k, v in m["jobs"].items()]
    if m["sql"]:
        recursos.append({"tipo": "Base Azure SQL serverless", "detalle": "Administrada por la identidad del stack"})
    if m["storage"]:
        recursos.append({"tipo": "Storage", "detalle": f"contenedores {', '.join(m['storage']['containers']) or '—'}; colas {', '.join(m['storage']['queues']) or '—'}"})
    if tipo == "web-completa":
        recursos.append({"tipo": "Static Web App", "detalle": "Free en S; Standard en M y L"})
    largo = max([len(f"ca-{proyecto}-{p['environment']}-{gp.REGION.get(p['location'], p['location'])}-{nombre}-{a}") for a in m["apps"]] or [0])
    guardrails = [
        {"label": "Catálogo y versión", "ok": True, "detail": f"{TIPOS[tipo]['modulo']} {gp.VERSION}"},
        {"label": f"Tier permitido en {p['environment']}", "ok": m["tier"] in gp.niveles_de(p), "detail": m["tier"]},
        {"label": "Región y entorno del proyecto", "ok": True, "detail": f"{p['location']}, {p['environment']}"},
        {"label": "Costo", "ok": usd <= gp.MAX_USD_SOLICITUD, "detail": f"≈ {usd:.2f} USD al mes (tope por solicitud {gp.MAX_USD_SOLICITUD:.0f})"},
        {"label": "Nombre de las Container Apps", "ok": largo <= 32, "detail": f"{largo} de 32 caracteres" if largo else "Sin apps"},
    ]
    uso = {"salidas": [f"stack_{nombre}"],
           "variables": {"AZURE_CLIENT_ID": "lo pone el stack", "KEY_VAULT_URI": "lo pone el stack",
                         **({"DB_SERVER": "lo pone el stack"} if m["sql"] else {}),
                         **({"BLOB_ENDPOINT": "lo pone el stack", "QUEUE_ENDPOINT": "lo pone el stack"} if m["storage"] else {})},
           "ejemplos": {"Python": "from azure.identity import DefaultAzureCredential\n"
                                  "from azure.keyvault.secrets import SecretClient\n"
                                  "secreto = SecretClient(os.environ['KEY_VAULT_URI'], DefaultAzureCredential()).get_secret('x').value",
                        "Pipeline": "Publica tu imagen y actualiza la app con `az containerapp update --image`: la del stack es de ejemplo."}}
    return {"file": archivo(nombre), "code": "\n".join(lineas), "guardrails": guardrails, "ok": all(g["ok"] for g in guardrails),
            "cost_usd": usd, "resources": recursos, "usage": uso, "manifest": m, "repo": p["repo"], "base": p["base"],
            "owner": correo or "el responsable del proyecto"}


def diferencias(antes: Dict[str, Any], despues: Dict[str, Any]) -> List[str]:
    """El *diff* del manifiesto en palabras, para quien revisa un cambio."""
    salida = []
    for k in ("tier", "sql", "expires_on"):
        if antes.get(k) != despues.get(k):
            salida.append(f"{k}: {antes.get(k)} → {despues.get(k)}")
    for k in ("apps", "jobs"):
        a, d = set(antes.get(k) or []), set(despues.get(k) or [])
        salida += [f"+ {k[:-1]} {x}" for x in sorted(d - a)] + [f"- {k[:-1]} {x}" for x in sorted(a - d)]
    for k in ("containers", "queues"):
        a, d = set((antes.get("storage") or {}).get(k, [])), set((despues.get("storage") or {}).get(k, []))
        salida += [f"+ {k[:-1]} {x}" for x in sorted(d - a)] + [f"- {k[:-1]} {x}" for x in sorted(a - d)]
    return salida


def _indice_por_solicitud(s) -> Dict[str, List[str]]:
    """Recursos vivos por su tag StackRequest (de cualquier mayúscula)."""
    from sqlalchemy import select

    from app.db.models import Resource

    indice: Dict[str, List[str]] = {}
    for uid, tags in s.execute(select(Resource.uid, Resource.tags).where(Resource.deleted_at.is_(None))):
        valor = next((str(v) for k, v in (tags or {}).items() if k.lower() == "stackrequest"), None)
        if valor:
            indice.setdefault(valor, []).append(uid)
    return indice


def verificar(ahora: Optional[datetime] = None) -> Dict[str, int]:
    """
    El ciclo de vida después del PR (fase 9.5), en cada recolección:
    fusionado → activo (con recursos) o incompleta (sin ellos a las 48 h); costo real a los 30 días; un cambio fusionado
    actualiza el manifiesto del stack; una baja fusionada lo retira; un efímero vencido recibe su baja; una excepción
    vencida vuelve a revisar el check de su PR.
    """
    from sqlalchemy import func, select

    from app.db import engine as db
    from app.db.models import CostDaily
    from app.db.models import GoldenPathRequest as Solicitud
    from app.dominios.activos import catalogo
    from app.dominios.activos import solicitudes as sol

    ahora = ahora or datetime.now(timezone.utc)
    hoy, cuenta = ahora.date(), {"activos": 0, "incompletos": 0, "costo_real": 0, "cambios": 0, "bajas": 0, "efimeros": 0, "excepciones": 0}
    avisos, efimeros = [], []
    with db.session_scope() as s:
        indice = _indice_por_solicitud(s)
        for f in s.scalars(select(Solicitud).where(Solicitud.kind.in_(("stack", "cambio", "baja", "especial")))):
            if f.kind == "stack" and f.status == "fusionado":
                if indice.get(str(f.id)):
                    f.status, f.verified_at, f.updated_at = "activo", ahora, ahora
                    sol._evento(s, f, sol.POLITICA, "verificada", "fusionado", "activo",
                                f"El inventario encontró {len(indice[str(f.id)])} recursos con StackRequest={f.id}.", ahora)
                    cuenta["activos"] += 1
                    try:  # entra al catálogo de servicios con su dueño (sus recursos llevan la tag Service del stack)
                        catalogo.guardar({"name": f.name, "product": f.project, "owner": f.requested_by}, sol.POLITICA)
                    except catalogo.ServicioInvalido:
                        pass  # ya registrado
                elif gp._utc(f.updated_at) < ahora - timedelta(hours=48):
                    f.status, f.updated_at = "incompleta", ahora
                    sol._evento(s, f, sol.POLITICA, "incompleta", "fusionado", "incompleta",
                                "A las 48 h del merge el inventario no encuentra recursos con su tag StackRequest: ¿se aplicó el PR?", ahora)
                    avisos.append((f.id, f"Stack {f.name}: incompleto", "No aparecen sus recursos a las 48 h del merge."))
                    cuenta["incompletos"] += 1
            elif f.kind == "stack" and f.status == "incompleta" and indice.get(str(f.id)):
                f.status, f.verified_at, f.updated_at = "activo", ahora, ahora
                sol._evento(s, f, sol.POLITICA, "verificada", "incompleta", "activo", "Aparecieron sus recursos.", ahora)
                cuenta["activos"] += 1
            if f.kind == "stack" and f.status == "activo" and f.real_cost_usd is None and f.verified_at \
                    and gp._utc(f.verified_at) <= ahora - timedelta(days=30):
                real = s.scalar(select(func.sum(CostDaily.billed_cost)).where(
                    CostDaily.resource_uid.in_(indice.get(str(f.id), [])), CostDaily.charge_date >= hoy - timedelta(days=30))) or 0
                f.real_cost_usd = round(float(real), 2)
                sol._evento(s, f, sol.POLITICA, "costo_real", None, None,
                            f"Costo real de 30 días: {f.real_cost_usd:.2f} USD; estimado {f.cost_usd:.2f} USD.", ahora)
                cuenta["costo_real"] += 1
            if f.kind in ("cambio", "baja") and f.status == "fusionado" and f.parent_id:
                padre = s.get(Solicitud, f.parent_id)
                if f.kind == "cambio" and padre and padre.manifest != f.manifest:
                    padre.manifest, padre.tier, padre.cost_usd, padre.expires_on, padre.updated_at = f.manifest, f.tier, f.cost_usd, f.expires_on, ahora
                    padre.real_cost_usd = None  # se vuelve a medir con el manifiesto nuevo
                    sol._evento(s, padre, sol.POLITICA, "cambio_aplicado", None, None, f"Solicitud #{f.id} fusionada.", ahora)
                    cuenta["cambios"] += 1
                if f.kind == "baja" and padre and padre.status != "retirado":
                    anterior, padre.status, padre.updated_at = padre.status, "retirado", ahora
                    sol._evento(s, padre, sol.POLITICA, "retirado", anterior, "retirado", f"Baja #{f.id} fusionada.", ahora)
                    cuenta["bajas"] += 1
                    try:
                        catalogo.borrar(catalogo._slug(padre.name))
                    except catalogo.NoExiste:
                        pass
            if f.kind == "stack" and f.expires_on and f.expires_on <= hoy and f.status in ("abierto", "fusionado", "activo", "incompleta"):
                ya = s.scalar(select(Solicitud.id).where(Solicitud.parent_id == f.id, Solicitud.kind == "baja",
                                                         Solicitud.status.notin_(("rechazada", "cancelada"))))
                if not ya:
                    efimeros.append(f.id)
            if f.kind == "especial" and f.expires_on and f.expires_on < hoy and f.status == "abierto" and f.checked_sha \
                    and f.check_ok is not False:  # una vez: el check ya en rojo no se vuelve a avisar
                f.checked_sha = None  # `actualizar` publica el check en rojo con el motivo
                sol._evento(s, f, sol.POLITICA, "excepcion_vencida", None, None, f"La excepción venció el {f.expires_on.isoformat()}.", ahora)
                avisos.append((f.id, f"Excepción #{f.id} vencida", f"{f.name} en {f.project}: el check de su PR queda en rojo."))
                cuenta["excepciones"] += 1
    for id_ in efimeros:  # fuera de la sesión: abre su propio PR
        sol.baja_por_politica(id_, "El ambiente efímero venció.")
        cuenta["efimeros"] += 1
    for id_, titulo, linea in avisos:
        sol._avisar({"id": id_, "status": titulo}, titulo, linea)
    return cuenta
