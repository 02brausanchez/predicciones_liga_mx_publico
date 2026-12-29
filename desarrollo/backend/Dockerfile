# syntax=docker/dockerfile:1
# Etapas:
#   base    -> dependencias de producción + código de la aplicación
#   test    -> base + pytest/pytest.ini. `tests/` está en .dockerignore: se monta
#              en solo lectura al ejecutar (funciona con o sin BuildKit):
#                docker build --target test -t predicciones-backend:test desarrollo/backend
#                docker run --rm -v ./desarrollo/backend/tests:/app/tests:ro predicciones-backend:test
#   runtime -> imagen de producción, usuario sin privilegios (etapa por defecto)

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app


FROM base AS test

COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY pytest.ini .
# SQLite en memoria por defecto; para PostgreSQL pasa -e DATABASE_URL=postgresql+psycopg://...
ENV DATABASE_URL=sqlite://
CMD ["pytest", "-q", "-p", "no:cacheprovider"]


FROM base AS runtime

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home \
       --home-dir /nonexistent --shell /usr/sbin/nologin app
USER 10001:10001

EXPOSE 8000

# --proxy-headers: la IP real llega de Caddy vía X-Forwarded-For, solo si la
# conexión viene de FORWARDED_ALLOW_IPS (lo define docker-compose.yml).
# Un único worker: el limitador de login vive en memoria del proceso (SEC-03).
CMD ["sh", "-c", "alembic upgrade head && python -m app.seed && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log --no-server-header --proxy-headers"]
