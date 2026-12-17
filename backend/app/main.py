"""
Punto de entrada del API de CloudOps Copilot.

Ejecutar en local desde backend/:

    uvicorn app.main:app --reload

`config` se importa primero porque carga el `.env`, y varios servicios leen sus
variables en tiempo de import.
"""

from contextlib import asynccontextmanager

from app.core import config  # noqa: F401  (carga el .env antes que el resto)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.core import ajustes
from app.core.container import start_cost_warmer
from app.db import engine as db
from app.routers import (
    admin, chat, compliance, finops, history, iac, incidents, inventory, k8s, legacy, me, recommendations, secops, settings,
    sync, teams,
)
from app.dominios.activos import api as activos
from app.dominios.plataforma import api as plataforma_ia
from app.dominios.plataforma import accesos as plataforma_accesos
from app.dominios.plataforma import revision as plataforma_revision
from app.dominios.plataforma import mcp as plataforma_mcp
from app.dominios.inicio import api as inicio
from app.dominios.costos import api as costos_dominio
from app.dominios.riesgo import api as riesgo
from app.dominios.operacion import api as operacion
from app.services.auth import auth_middleware, startup_banner
from app.services.bot_auth import startup_banner as bot_startup_banner


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.ensure_data_dirs()
    ajustes.aplicar_a_config()  # tags, topes del modelo: lo guardado en Plataforma → Ajustes
    startup_banner()
    bot_startup_banner()
    start_cost_warmer()
    yield


app = FastAPI(
    title=config.APP_NAME,
    version=config.APP_VERSION,
    description=(
        "Copiloto de operaciones cloud para Azure: inventario y gobernanza, "
        "FinOps, SecOps, cobertura de IaC y agentes conversacionales."
    ),
    lifespan=lifespan,
)


@app.exception_handler(db.DatabaseUnavailable)
@app.exception_handler(PoolTimeout)
async def _base_ocupada(request, exc):
    """Base pausada o pool agotado (plan 15, D3): 503 con Retry-After, no un 500 genérico."""
    print(f"[db] {type(exc).__name__} en {request.method} {request.url.path}: {str(exc)[:200]}")
    return JSONResponse({"detail": "La base de datos está ocupada o reanudándose; reintenta en unos segundos."},
                        status_code=503, headers={"Retry-After": "5"})

app.middleware("http")(auth_middleware)

# CORS se registra despues para que quede por fuera: Starlette aplica los
# middlewares en orden inverso al de registro, y las respuestas 401 del
# middleware de autenticacion deben salir con cabeceras CORS para que el
# navegador pueda leer el motivo del rechazo. Nunca "*" junto con
# allow_credentials, que el navegador rechaza y ademas expone el API al mundo.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    # PUT (ajustes) y DELETE (silencios) también: sin ellos, el navegador bloquea esas acciones del panel.
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-Ver-Como"],
)

for modulo in (k8s, finops, secops, inventory, iac, sync, teams, recommendations, chat, admin, history, compliance, me,
               incidents, settings, activos, riesgo, costos_dominio, plataforma_ia, plataforma_mcp, plataforma_accesos, plataforma_revision, inicio, operacion, legacy):
    app.include_router(modulo.router)
