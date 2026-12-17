# syntax=docker/dockerfile:1
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data

WORKDIR /srv

# Librerias del sistema que necesita mssql-python (driver de Azure SQL); el
# driver ODBC viene dentro del paquete.
# upgrade: parches de seguridad de Debian antes de que salga una imagen base nueva (Trivy falla con HIGH).
# shortcut: la caché de GitHub Actions reusa esta capa y no trae parches nuevos; cambiar la fecha la rehace. Si se repite seguido, pasarla como build-arg semanal desde container-build.
ARG PARCHES_DEBIAN=2026-12-16
RUN apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends libltdl7 libkrb5-3 libgssapi-krb5-2 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# pip no hace falta en ejecucion y trae sus propias dependencias empaquetadas
# (urllib3, certifi...), que Trivy reporta aunque la aplicacion no las use.
RUN pip install -r requirements.txt && pip uninstall -y pip

COPY app ./app
COPY conocimiento ./conocimiento
COPY pipelines ./pipelines
COPY migrations ./migrations
COPY alembic.ini .

# Usuario sin privilegios: el API solo lee de Azure y escribe en DATA_DIR.
RUN useradd --create-home --uid 10001 copilot \
    && mkdir -p /data && chown copilot:copilot /data
USER copilot

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/openapi.json')" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
