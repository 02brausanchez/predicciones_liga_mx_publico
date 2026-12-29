from datetime import datetime, time, timedelta
from decimal import Decimal
import json
from types import ModuleType, SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CheckConstraint

from app.core.config import get_settings
from app.core.database import Base
from app.core.timezone import MEXICO_CITY
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
    SuscripcionPush,
)
from app.services import api_deportiva_srv
from app.services import scheduler_srv
from app.services.evaluacion_srv import (
    CODE_ALPHABET,
    evaluate_match,
    expire_rewards,
    expiration_at,
    generate_reward_code,
    is_exact_prediction,
    is_reward_expired,
)
from app.services.push_srv import notify_reward_release


@compiles(CheckConstraint, "sqlite")
def compile_sqlite_check(constraint: CheckConstraint, compiler, **kwargs) -> str:
    if constraint.name == "ck_codigos_formato":
        return "CHECK (length(codigo) = 5)"
    return compiler.visit_check_constraint(constraint, **kwargs)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def _entities(session: Session):
    business = Negocio(
        slug="los-peques",
        nombre="Los Peques",
        logo_filename="los-peques.png",
        hora_inicio_participacion=time(11),
        hora_fin_participacion=time(19),
        compra_minima=Decimal("50"),
        descripcion_premio="2 paletas",
    )
    phase = FaseTorneo(
        nombre="Cuartos de Final",
        torneo="Apertura 2026",
        orden=1,
        activa=True,
    )
    session.add_all([business, phase])
    session.flush()
    participant = ParticipanteAnonimo(
        negocio_id=business.id,
        browser_token=uuid4(),
        acepto_reglas=True,
    )
    match = Partido(
        fase_id=phase.id,
        api_external_id="external-1",
        equipo_local_slug="america",
        equipo_visitante_slug="atlas",
        fecha_hora_inicio=datetime(2026, 11, 30, 20, tzinfo=MEXICO_CITY),
    )
    session.add_all([participant, match])
    session.flush()
    return business, phase, participant, match


def test_pu05_generated_codes_use_only_the_allowed_alphabet() -> None:
    codes = [generate_reward_code() for _ in range(1000)]
    assert all(len(code) == 5 and set(code) <= set(CODE_ALPHABET) for code in codes)
    assert all(not set(code) & set("0O1I") for code in codes)


def test_pu06_only_exact_score_is_a_winning_prediction() -> None:
    assert is_exact_prediction(2, 1, 2, 1)
    assert not is_exact_prediction(1, 0, 2, 1)

def test_pu06_evaluation_marks_exact_score_and_retains_reward(
    db_session: Session,
) -> None:
    business, phase, participant, match = _entities(db_session)
    other_participant = ParticipanteAnonimo(
        negocio_id=business.id,
        browser_token=uuid4(),
        acepto_reglas=True,
    )
    match.goles_local_final = 2
    match.goles_visitante_final = 1
    db_session.add(other_participant)
    db_session.flush()
    exact = Pronostico(
        participante_id=participant.id,
        partido_id=match.id,
        goles_local=2,
        goles_visitante=1,
    )
    trend_only = Pronostico(
        participante_id=other_participant.id,
        partido_id=match.id,
        goles_local=1,
        goles_visitante=0,
    )
    db_session.add_all([exact, trend_only])

    awards = evaluate_match(db_session, match)

    assert exact.acertado is True
    assert trend_only.acertado is False
    assert awards[business.slug] == 1
    code = db_session.scalar(
        select(CodigoRecompensa).where(
            CodigoRecompensa.participante_id == participant.id
        )
    )
    assert code.estado == "RETENIDO"
    assert code.partido_id == match.id


def test_pu08_codes_expire_seven_natural_days_after_sending() -> None:
    sent_at = datetime(2026, 11, 1, 10, 0, tzinfo=MEXICO_CITY)
    assert not is_reward_expired(
        sent_at, sent_at + timedelta(days=6, hours=13, minutes=59)
    )
    assert is_reward_expired(sent_at, sent_at + timedelta(days=7, seconds=1))
    assert expiration_at(sent_at) == sent_at + timedelta(days=7)

def test_pu08_expiration_job_marks_only_elapsed_valid_codes(
    db_session: Session,
) -> None:
    business, phase, participant, match = _entities(db_session)
    now = datetime(2026, 11, 10, 12, 0, tzinfo=MEXICO_CITY)
    expired = CodigoRecompensa(
        negocio_id=business.id,
        fase_id=phase.id,
        participante_id=participant.id,
        partido_id=match.id,
        codigo="ABC23",
        estado="VALIDO",
        fecha_envio=now - timedelta(days=7, seconds=1),
        fecha_vencimiento=now - timedelta(seconds=1),
    )
    future_participant = ParticipanteAnonimo(
        negocio_id=business.id,
        browser_token=uuid4(),
        acepto_reglas=True,
    )
    db_session.add(future_participant)
    db_session.flush()
    still_valid = CodigoRecompensa(
        negocio_id=business.id,
        fase_id=phase.id,
        participante_id=future_participant.id,
        partido_id=match.id,
        codigo="DEF45",
        estado="VALIDO",
        fecha_envio=now,
        fecha_vencimiento=now + timedelta(days=7),
    )
    db_session.add_all([expired, still_valid])
    db_session.commit()

    assert expire_rewards(db_session, now) == 1
    assert expired.estado == "VENCIDO"
    assert still_valid.estado == "VALIDO"


def test_pu13_sports_reschedule_preserves_predictions(db_session: Session) -> None:
    _, _, participant, match = _entities(db_session)
    prediction = Pronostico(
        participante_id=participant.id,
        partido_id=match.id,
        goles_local=2,
        goles_visitante=1,
    )
    db_session.add(prediction)
    db_session.commit()

    updated = datetime(2026, 12, 1, 21, 30, tzinfo=MEXICO_CITY)
    count = api_deportiva_srv.sync_matches(
        db_session,
        [
            {
                "external_id": "external-1",
                "fase": "Cuartos de Final",
                "equipo_local_slug": "america",
                "equipo_visitante_slug": "atlas",
                "fecha_hora_inicio": updated.isoformat(),
            }
        ],
    )

    assert count == 1
    assert match.fecha_hora_inicio == updated
    assert db_session.scalar(
        select(Pronostico).where(Pronostico.partido_id == match.id)
    ).goles_local == 2


def test_sports_client_returns_empty_without_configured_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SPORTS_API_BASE_URL", "")
    get_settings.cache_clear()
    try:
        assert api_deportiva_srv.fetch_sports_matches() == []
    finally:
        get_settings.cache_clear()


def test_sports_client_uses_api_key_and_accepts_data_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SPORTS_API_BASE_URL", "https://sports.example/v1/")
    monkeypatch.setenv("SPORTS_API_KEY", "sports-test-key")
    get_settings.cache_clear()
    captured = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"data": [{"id": "external-42"}]}

    def fake_get(url, *, params, headers, timeout):
        captured.update(url=url, params=params, headers=headers, timeout=timeout)
        return FakeResponse()

    monkeypatch.setattr(api_deportiva_srv.httpx, "get", fake_get)
    try:
        assert api_deportiva_srv.fetch_sports_matches() == [
            {"id": "external-42"}
        ]
    finally:
        get_settings.cache_clear()
    assert captured == {
        "url": "https://sports.example/v1/fixtures",
        "params": {"league": 262, "season": 2026},
        "headers": {"x-apisports-key": "sports-test-key"},
        "timeout": 10.0,
    }


def test_sports_client_accepts_api_football_environment_aliases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SPORTS_API_BASE_URL", raising=False)
    monkeypatch.delenv("SPORTS_API_KEY", raising=False)
    monkeypatch.setenv("SPORTS_API_URL", "https://football.example/v1")
    monkeypatch.setenv("API_FOOTBALL_KEY", "football-test-key")
    get_settings.cache_clear()
    captured = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"matches": []}

    def fake_get(url, *, params, headers, timeout):
        captured.update(url=url, params=params, headers=headers, timeout=timeout)
        return FakeResponse()

    monkeypatch.setattr(api_deportiva_srv.httpx, "get", fake_get)
    try:
        assert api_deportiva_srv.fetch_sports_matches() == []
    finally:
        get_settings.cache_clear()

    assert captured["url"] == "https://football.example/v1/fixtures"
    assert captured["params"] == {"league": 262, "season": 2026}
    assert captured["headers"] == {"x-apisports-key": "football-test-key"}


def test_sports_sync_skips_invalid_records_and_handles_provider_states(
    db_session: Session,
) -> None:
    _, phase, _, match = _entities(db_session)
    match.origen_datos = "MANUAL"
    records = [
        {
            "external_id": "invalid-time",
            "fase": "Cuartos de Final",
            "home": "local",
            "away": "visitante",
            "kickoff": "not-a-date",
        },
        {
            "external_id": "regular-season",
            "fase": "Fase Regular",
            "home": "local",
            "away": "visitante",
            "kickoff": "2026-12-01T20:00:00-06:00",
        },
        {
            "id": "scheduled-default-phase",
            "homeTeam": {"name": "local"},
            "awayTeam": {"slug": "visitante"},
            "utcDate": "2026-12-01T20:00:00Z",
            "status": "SCHEDULED",
        },
        {
            "match_id": "finished-nested-score",
            "phase": {"name": "Cuartos de Final"},
            "home": "local",
            "away": "visitante",
            "start_time": "2026-12-01T20:00:00Z",
            "status": "FINISHED",
            "score": {"fullTime": {"home": 2, "away": 1}},
        },
        {
            "external_id": "suspended-match",
            "fase": "Cuartos de Final",
            "home": "local",
            "away": "visitante",
            "kickoff": "2026-12-01T20:00:00Z",
            "status": "POSTPONED",
        },
        {
            "external_id": "invalid-score",
            "fase": "Cuartos de Final",
            "home": "local",
            "away": "visitante",
            "kickoff": "2026-12-01T20:00:00Z",
            "status": "FT",
            "home_score": 100,
            "away_score": 0,
        },
        {
            "external_id": "external-1",
            "fase": "Cuartos de Final",
            "home": "must-not-replace-manual",
            "away": "visitor",
            "kickoff": "2026-12-01T20:00:00Z",
        },
    ]

    assert api_deportiva_srv.sync_matches(db_session, records) == 3
    scheduled = db_session.scalar(
        select(Partido).where(
            Partido.api_external_id == "scheduled-default-phase"
        )
    )
    finished = db_session.scalar(
        select(Partido).where(
            Partido.api_external_id == "finished-nested-score"
        )
    )
    suspended = db_session.scalar(
        select(Partido).where(Partido.api_external_id == "suspended-match")
    )
    invalid_score = db_session.scalar(
        select(Partido).where(Partido.api_external_id == "invalid-score")
    )
    assert scheduled is not None and scheduled.estado == "PROGRAMADO"
    assert scheduled.fase_id == phase.id
    assert scheduled.origen_datos == "AUTOMATICO"
    assert finished is not None and finished.estado == "FINALIZADO_RETENIDO"
    assert (finished.goles_local_final, finished.goles_visitante_final) == (2, 1)
    assert suspended is not None and suspended.estado == "SUSPENDIDO"
    assert invalid_score is not None and invalid_score.estado == "PROGRAMADO"
    assert match.equipo_local_slug == "america"


def test_pu14_external_failure_does_not_create_a_result_or_block_manual(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, _, match = _entities(db_session)

    def unavailable():
        raise httpx.ConnectError(
            "service unavailable",
            request=httpx.Request("GET", "https://sports.example/matches"),
        )

    monkeypatch.setattr(api_deportiva_srv, "fetch_sports_matches", unavailable)
    assert api_deportiva_srv.sync_matches(db_session) == 0
    assert match.goles_local_final is None

    match.origen_datos = "MANUAL"
    match.goles_local_final = 2
    match.goles_visitante_final = 0
    match.estado = "FINALIZADO_RETENIDO"
    db_session.commit()
    assert match.origen_datos == "MANUAL"
    assert match.goles_local_final == 2


def test_scheduler_registers_jobs_once_and_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeScheduler:
        running = False

        def __init__(self) -> None:
            self.jobs = []
            self.shutdown_called = False

        def add_job(self, function, trigger, **options) -> None:
            self.jobs.append((function, trigger, options))

        def start(self) -> None:
            self.running = True

        def shutdown(self, *, wait: bool) -> None:
            self.shutdown_called = True
            self.running = False

    fake_scheduler = FakeScheduler()
    monkeypatch.setattr(scheduler_srv, "scheduler", fake_scheduler)
    get_settings.cache_clear()
    try:
        scheduler_srv.start_scheduler()
        scheduler_srv.start_scheduler()
        assert len(fake_scheduler.jobs) == 2
        assert [job[2]["id"] for job in fake_scheduler.jobs] == [
            "sports-match-sync",
            "reward-expiration",
        ]
        scheduler_srv.stop_scheduler()
        assert fake_scheduler.shutdown_called
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("fails", [False, True])
def test_pu16_push_failure_never_changes_release_or_exposes_code(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    fails: bool,
) -> None:
    business, phase, participant, match = _entities(db_session)
    subscription = SuscripcionPush(
        participante_id=participant.id,
        endpoint="https://fcm.googleapis.com/fcm/send/subscription",
        p256dh="public-key",
        auth="auth-secret",
    )
    code = CodigoRecompensa(
        negocio_id=business.id,
        fase_id=phase.id,
        partido_id=match.id,
        participante_id=participant.id,
        codigo="ABC23",
        estado="VALIDO",
        fecha_envio=datetime.now(MEXICO_CITY),
        fecha_vencimiento=datetime.now(MEXICO_CITY) + timedelta(days=7),
    )
    db_session.add_all([subscription, code])
    db_session.commit()
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    monkeypatch.setenv("APP_DOMAIN", "https://app.example")
    get_settings.cache_clear()

    calls: list[str] = []

    class FakeWebPushException(Exception):
        response = SimpleNamespace(status_code=503)

    def fake_webpush(**kwargs):
        calls.append(kwargs["data"])
        if fails:
            raise FakeWebPushException("delivery failed")

    fake_module = ModuleType("pywebpush")
    fake_module.webpush = fake_webpush
    fake_module.WebPushException = FakeWebPushException
    monkeypatch.setitem(__import__("sys").modules, "pywebpush", fake_module)
    try:
        notify_reward_release(db_session, [code], {business.id: business.slug})
    finally:
        get_settings.cache_clear()

    assert len(calls) == 1
    assert "ABC23" not in calls[0]
    assert json.loads(calls[0])["url"] == "/p/los-peques?view=history"
    assert code.estado == "VALIDO"
    assert db_session.get(SuscripcionPush, subscription.id) is not None


def test_club_names_match_canonical_logo_catalog() -> None:
    from app.services.push_srv import club_name

    # Deben coincidir con `name` en included-logos.json (los muestra el frontend).
    assert club_name("cd-guadalajara") == "Chivas Guadalajara"
    assert club_name("club-leon") == "Club León"
    assert club_name("tigres-uanl") == "Tigres UANL"
    assert club_name("queretaro-fc") == "Querétaro FC"
    assert club_name("atletico-san-luis") == "Atlético San Luis"
