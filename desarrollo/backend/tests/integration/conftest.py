from datetime import datetime
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CheckConstraint

from app.core.config import get_settings
from app.core.rate_limit import login_rate_limiter
from app.core.database import Base, get_db
from app.core.timezone import MEXICO_CITY
from app.main import app
from app.models import FaseTorneo


@compiles(CheckConstraint, "sqlite")
def compile_sqlite_check(constraint: CheckConstraint, compiler, **kwargs) -> str:
    # SQLite cannot parse PostgreSQL's regex operator; production retains the DB check.
    if constraint.name == "ck_codigos_formato":
        return "CHECK (length(codigo) = 5)"
    return compiler.visit_check_constraint(constraint, **kwargs)


@pytest.fixture
def api_context(monkeypatch):
    database_url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "sqlite://"
    )
    # Compose supplies PostgreSQL; SQLite is the local fallback when no test DB is configured.
    schema_name = f"test_entrega01_{uuid4().hex}"
    postgres = database_url.startswith("postgresql")
    if postgres:
        engine = create_engine(database_url, pool_pre_ping=True)
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        testing_engine = engine.execution_options(
            schema_translate_map={None: schema_name}
        )
    else:
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False}
            if database_url.startswith("sqlite")
            else {},
            poolclass=StaticPool if database_url == "sqlite://" else None,
        )
        testing_engine = engine

    # El limitador de login vive en memoria del proceso: cada prueba empieza limpia.
    login_rate_limiter.reset()
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET_KEY", "integration-test-secret-key-at-least-32")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "AdminLigaMX2027!")
    monkeypatch.setenv("INITIAL_PIN_LOS_PEQUES", "1234")
    monkeypatch.setenv("INITIAL_PIN_NUEVO_MILENIO", "5678")
    get_settings.cache_clear()

    Base.metadata.create_all(testing_engine)
    testing_sessions = sessionmaker(
        bind=testing_engine,
        autoflush=False,
        expire_on_commit=False,
    )
    monkeypatch.setattr("app.seed.SessionLocal", testing_sessions)
    from app.seed import seed

    seed()
    with testing_sessions.begin() as session:
        phase = FaseTorneo(
            nombre="Cuartos de Final",
            torneo="Apertura 2026",
            orden=1,
            activa=True,
        )
        session.add(phase)
        session.flush()
        phase_id = phase.id

    def override_get_db():
        with testing_sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    fixed_now = datetime(2026, 11, 29, 18, 30, tzinfo=MEXICO_CITY)
    monkeypatch.setattr(
        "app.services.participacion_srv.now_mexico_city",
        lambda: fixed_now,
    )
    monkeypatch.setattr("app.api.v1.publico.now_mexico_city", lambda: fixed_now)
    monkeypatch.setattr("app.api.v1.admin.now_mexico_city", lambda: fixed_now)
    monkeypatch.setattr("app.services.codigos_srv.now_mexico_city", lambda: fixed_now)
    monkeypatch.setattr(
        "app.services.api_deportiva_srv.now_mexico_city", lambda: fixed_now
    )

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "sessions": testing_sessions,
                "phase_id": phase_id,
                "now": fixed_now,
            }
    finally:
        login_rate_limiter.reset()
        app.dependency_overrides.clear()
        get_settings.cache_clear()
        if postgres:
            with engine.begin() as connection:
                connection.execute(
                    text(f'DROP SCHEMA "{schema_name}" CASCADE')
                )
        engine.dispose()
