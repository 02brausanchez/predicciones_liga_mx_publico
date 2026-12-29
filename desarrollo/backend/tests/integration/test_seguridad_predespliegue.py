"""Pruebas del lote de seguridad previo al despliegue (SEC-01/02/03/09, REF-03/04)."""

import base64
import json
import os
import socket
import sys
import threading
import time
from types import ModuleType
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
import requests
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.rate_limit import LoginRateLimiter
from app.main import app
from app.models import ParticipanteAnonimo, SuscripcionPush
from app.schemas.admin import validate_push_endpoint
from app.services import api_deportiva_srv, push_srv

LOGIN = "/api/v1/personal/login"
SUBSCRIBE = "/api/v1/publico/los-peques/push/suscribir"
PROD_DOMAIN = "predicciones.example.com"
STRONG = {
    "jwt_secret_key": "f3c1" * 16,
    "database_url": "postgresql+psycopg://predicciones_user:Zq8vN2kLp4@db:5432/predicciones_ligamx",
    "postgres_password": "Zq8vN2kLp4",
    "initial_admin_password": "Dueno2027Seguro",
}


# --- SEC-01: validador fail-fast de secretos de ejemplo ---------------------


@pytest.fixture
def clean_settings_env(monkeypatch):
    for name in (
        "APP_DOMAIN",
        "JWT_SECRET_KEY",
        "DATABASE_URL",
        "POSTGRES_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("field", "value", "variable"),
    [
        ("jwt_secret_key", "replace_with_a_generated_secret_of_at_least_32_characters", "JWT_SECRET_KEY"),
        (
            "database_url",
            "postgresql+psycopg://predicciones_user:cambiar_en_produccion@db:5432/predicciones_ligamx",
            "DATABASE_URL",
        ),
        ("postgres_password", "cambiar_en_produccion", "POSTGRES_PASSWORD"),
        ("initial_admin_password", "AdminLigaMX2027!", "INITIAL_ADMIN_PASSWORD"),
    ],
)
def test_settings_reject_example_secrets_outside_localhost(
    clean_settings_env, field, value, variable
) -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, app_domain=PROD_DOMAIN, **{**STRONG, field: value})
    message = str(error.value)
    assert variable in message
    # El error de arranque nombra la variable, pero nunca vuelca valores.
    assert value not in message
    assert all(secret not in message for secret in STRONG.values())


@pytest.mark.parametrize("domain", ["localhost", "127.0.0.1", " LOCALHOST "])
def test_settings_allow_example_values_for_local_development(
    clean_settings_env, domain
) -> None:
    settings = Settings(
        _env_file=None,
        app_domain=domain,
        jwt_secret_key="replace_with_a_generated_secret_of_at_least_32_characters",
        initial_admin_password="AdminLigaMX2027!",
    )
    assert settings.app_domain == domain


def test_settings_accept_generated_secrets_in_production(clean_settings_env) -> None:
    settings = Settings(_env_file=None, app_domain=PROD_DOMAIN, **STRONG)
    assert settings.app_domain == PROD_DOMAIN


def test_default_database_url_has_no_embedded_password(clean_settings_env) -> None:
    default_url = Settings(_env_file=None).database_url
    assert urlsplit(default_url.replace("postgresql+psycopg", "postgresql")).password is None


# --- SEC-02: endpoint push sin SSRF y envío con timeout ---------------------


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc123",
        "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
        "https://web.push.apple.com/QGuQyavXutnMH",
        "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA",
        "https://fcm.googleapis.com:443/fcm/send/abc123",
    ],
)
def test_push_endpoint_allows_browser_push_services(endpoint) -> None:
    assert validate_push_endpoint(endpoint) == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/abc",  # sin TLS
        "https://169.254.169.254/latest/meta-data",  # metadata de la nube
        "https://127.0.0.1/push",
        "https://[::1]/push",
        "https://10.0.0.5/push",
        "https://localhost/push",
        "https://db:5432/",
        "https://backend:8000/api/v1/personal/login",
        "https://fcm.googleapis.com:8443/fcm/send/abc",  # puerto no estándar
        "https://user:secret@fcm.googleapis.com/fcm/send/abc",  # credenciales
        "https://googleapis.com.evil.example/push",
        "https://evilgoogleapis.com/push",
        "https://googleapis.com/push",  # solo subdominios
        "ftp://fcm.googleapis.com/x",
        "https://fcm.googleapis.com:notaport/x",
        "not a url",
    ],
)
def test_push_endpoint_rejects_internal_or_unknown_hosts(endpoint) -> None:
    with pytest.raises(ValueError):
        validate_push_endpoint(endpoint)


def _accepted_participant(context) -> tuple[str, object]:
    token = str(uuid4())
    response = context["client"].post(
        "/api/v1/publico/los-peques/aceptar-reglas",
        headers={"X-Browser-Token": token},
    )
    assert response.status_code in (200, 201)
    return token, UUID(response.json()["participante_id"])


def test_push_subscription_api_rejects_ssrf_endpoint(api_context) -> None:
    context = api_context
    token, _ = _accepted_participant(context)
    for endpoint in (
        "https://169.254.169.254/latest/meta-data",
        "http://backend:8000/api/v1/admin/partidos",
        "https://fcm.googleapis.com/x?" + "a" * 2100,
    ):
        response = context["client"].post(
            SUBSCRIBE,
            headers={"X-Browser-Token": token},
            json={"endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"}},
        )
        assert response.status_code == 422
    oversized_key = context["client"].post(
        SUBSCRIBE,
        headers={"X-Browser-Token": token},
        json={
            "endpoint": "https://fcm.googleapis.com/fcm/send/ok",
            "keys": {"p256dh": "k" * 300, "auth": "a"},
        },
    )
    assert oversized_key.status_code == 422
    with context["sessions"]() as session:
        assert session.scalars(select(SuscripcionPush)).all() == []


def _vapid_env(monkeypatch) -> None:
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    get_settings.cache_clear()


def test_push_probe_survives_timeout_and_uses_shared_session(
    api_context, monkeypatch
) -> None:
    context = api_context
    _, participant_id = _accepted_participant(context)
    with context["sessions"].begin() as session:
        for name in ("lento", "rapido"):
            session.add(
                SuscripcionPush(
                    participante_id=participant_id,
                    endpoint=f"https://fcm.googleapis.com/fcm/send/{name}",
                    p256dh="p256dh-key",
                    auth="auth-key",
                )
            )

    _vapid_env(monkeypatch)
    calls: list[dict] = []
    fake_module = ModuleType("pywebpush")
    fake_module.WebPushException = type("FakeWebPushException", (Exception,), {})

    def fake_webpush(**kwargs):
        calls.append(kwargs)
        if kwargs["subscription_info"]["endpoint"].endswith("/lento"):
            raise requests.exceptions.ReadTimeout("push service did not answer")

    fake_module.webpush = fake_webpush
    monkeypatch.setitem(sys.modules, "pywebpush", fake_module)
    try:
        response = context["client"].post(
            "/api/v1/admin/notificaciones/prueba", headers=_admin_headers(context)
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    body = response.json()
    assert body["estado"] == "PARCIAL"
    assert (body["intentados"], body["enviados"], body["fallidos"]) == (2, 1, 1)
    assert "Sin respuesta del servicio Push" in body["errores"][0]["detalle"]
    assert all(call["timeout"] == push_srv.PUSH_TIMEOUT_SECONDS == 5 for call in calls)
    assert all(isinstance(call["requests_session"], requests.Session) for call in calls)
    assert calls[0]["requests_session"] is calls[1]["requests_session"]
    with context["sessions"]() as session:
        # Un timeout no borra la suscripción (solo 404/410 lo hacen).
        assert len(session.scalars(select(SuscripcionPush)).all()) == 2


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_deliver_gives_up_on_a_hanging_push_service(monkeypatch) -> None:
    """Con pywebpush real: un servicio que nunca responde no bloquea al backend."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from py_vapid import Vapid01

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    accepted: list[socket.socket] = []
    stop = threading.Event()

    def accept_and_hang() -> None:
        listener.settimeout(5)
        try:
            connection, _ = listener.accept()
            accepted.append(connection)
            stop.wait(10)
        except OSError:
            return

    threading.Thread(target=accept_and_hang, daemon=True).start()
    vapid = Vapid01()
    vapid.generate_keys()
    client_key = ec.generate_private_key(ec.SECP256R1())
    subscription = SuscripcionPush(
        participante_id=uuid4(),
        endpoint=f"http://127.0.0.1:{listener.getsockname()[1]}/push",
        p256dh=_b64(
            client_key.public_key().public_bytes(
                serialization.Encoding.X962,
                serialization.PublicFormat.UncompressedPoint,
            )
        ),
        auth=_b64(os.urandom(16)),
    )
    monkeypatch.setenv(
        "VAPID_PRIVATE_KEY",
        _b64(vapid.private_key.private_numbers().private_value.to_bytes(32, "big")),
    )
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    monkeypatch.setattr(push_srv, "PUSH_TIMEOUT_SECONDS", 1)
    get_settings.cache_clear()
    started = time.monotonic()
    try:
        result = push_srv._deliver(subscription, {"title": "x"})
    finally:
        stop.set()
        get_settings.cache_clear()
        for connection in accepted:
            connection.close()
        listener.close()
    assert result == push_srv.NO_HTTP_RESPONSE
    assert time.monotonic() - started < 4


# --- SEC-03: limitador de login con backoff ---------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_rate_limiter_pair_backoff_is_progressive_and_capped() -> None:
    clock = _Clock()
    limiter = LoginRateLimiter(clock=clock)
    for _ in range(4):
        assert limiter.register_failure("1.1.1.1", "ENCARGADO:los-peques") is None
    block = limiter.register_failure("1.1.1.1", "ENCARGADO:los-peques")
    assert (block.scope, block.retry_after) == ("CUENTA", 60)
    clock.now += 59
    assert limiter.check("1.1.1.1", "ENCARGADO:los-peques").scope == "CUENTA"
    clock.now += 2
    assert limiter.check("1.1.1.1", "ENCARGADO:los-peques") is None
    durations = []
    for _ in range(6):
        durations.append(limiter.register_failure("1.1.1.1", "ENCARGADO:los-peques").retry_after)
        clock.now += durations[-1] + 1
    assert durations == [120, 240, 480, 900, 900, 900]


def test_rate_limiter_does_not_lock_the_account_for_other_devices() -> None:
    limiter = LoginRateLimiter(clock=_Clock())
    for _ in range(5):
        limiter.register_failure("198.51.100.7", "ENCARGADO:los-peques")
    assert limiter.check("198.51.100.7", "ENCARGADO:los-peques") is not None
    assert limiter.check("203.0.113.20", "ENCARGADO:los-peques") is None
    assert limiter.check("198.51.100.7", "ENCARGADO:el-nuevo-milenio") is None


def test_rate_limiter_blocks_origin_spraying_many_accounts() -> None:
    clock = _Clock()
    limiter = LoginRateLimiter(clock=clock)
    accounts = ["ADMINISTRADOR", "ENCARGADO:los-peques", "ENCARGADO:el-nuevo-milenio", "ENCARGADO:x", "ENCARGADO:y"]
    block = None
    for account in accounts:
        for _ in range(4):
            block = limiter.register_failure("192.0.2.1", account)
    assert block is not None and block.scope == "ORIGEN"
    assert limiter.check("192.0.2.1", "ENCARGADO:otra").scope == "ORIGEN"
    assert limiter.check("192.0.2.99", "ADMINISTRADOR") is None
    clock.now += 15 * 60 + 1
    assert limiter.check("192.0.2.1", "ENCARGADO:otra") is None


def test_rate_limiter_success_and_reset_clear_the_pair() -> None:
    limiter = LoginRateLimiter(clock=_Clock())
    for _ in range(4):
        limiter.register_failure("1.1.1.1", "ADMINISTRADOR")
    limiter.register_success("1.1.1.1", "ADMINISTRADOR")
    assert limiter.register_failure("1.1.1.1", "ADMINISTRADOR") is None
    for _ in range(5):
        limiter.register_failure("2.2.2.2", "ADMINISTRADOR")
    limiter.reset_account("ADMINISTRADOR")
    assert limiter.check("2.2.2.2", "ADMINISTRADOR") is None


def test_rate_limiter_memory_is_bounded() -> None:
    limiter = LoginRateLimiter(clock=_Clock(), max_entries=100)
    for index in range(1000):
        limiter.register_failure(f"10.0.{index // 256}.{index % 256}", "ADMINISTRADOR")
    assert len(limiter._pairs) + len(limiter._origins) <= 100


def test_login_lockout_is_per_device_not_global(api_context) -> None:
    client = api_context["client"]
    wrong = {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "9999"}
    for _ in range(5):
        assert client.post(LOGIN, json=wrong).status_code == 401
    assert client.post(LOGIN, json={**wrong, "pin": "1234"}).status_code == 423

    from fastapi.testclient import TestClient

    other_device = TestClient(app, client=("203.0.113.50", 50000))
    response = other_device.post(LOGIN, json={**wrong, "pin": "1234"})
    assert response.status_code == 200


def test_login_rate_limits_an_origin_spraying_accounts(api_context, caplog) -> None:
    client = api_context["client"]
    attempts = [
        {"rol": "ADMINISTRADOR", "password": "Incorrecta123"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "0000"},
        {"rol": "ENCARGADO", "negocio_slug": "el-nuevo-milenio", "pin": "0000"},
        {"rol": "ENCARGADO", "negocio_slug": "no-existe-1", "pin": "0000"},
        {"rol": "ENCARGADO", "negocio_slug": "no-existe-2", "pin": "0000"},
    ]
    with caplog.at_level("WARNING", logger="app.security"):
        for payload in attempts:
            for _ in range(4):
                assert client.post(LOGIN, json=payload).status_code == 401
        limited = client.post(
            LOGIN, json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"}
        )
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "login_fallido" in messages and "login_origen_limitado" in messages
    # Los logs de seguridad nunca incluyen la IP del cliente (RN-03).
    assert "testclient" not in messages


def test_global_account_lock_only_after_many_failures(api_context) -> None:
    """Ataque distribuido: cada origen falla 4 veces; la BD bloquea a los 30 fallos."""
    from fastapi.testclient import TestClient

    from app.services.personal_srv import MAX_FAILED_ATTEMPTS

    wrong = {"rol": "ENCARGADO", "negocio_slug": "el-nuevo-milenio", "pin": "0000"}
    for index in range(MAX_FAILED_ATTEMPTS // 3):
        attacker = TestClient(app, client=(f"198.51.100.{index + 1}", 4000))
        for _ in range(3):
            assert attacker.post(LOGIN, json=wrong).status_code == 401
    owner = TestClient(app, client=("203.0.113.77", 4000))
    assert owner.post(LOGIN, json={**wrong, "pin": "5678"}).status_code == 423


# --- SEC-09: tamaño de entradas ---------------------------------------------


def test_login_rejects_oversized_credentials(api_context) -> None:
    client = api_context["client"]
    assert client.post(
        LOGIN, json={"rol": "ADMINISTRADOR", "password": "A1" * 37}
    ).status_code == 422
    assert client.post(
        LOGIN, json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "12345"}
    ).status_code == 422
    assert client.post(
        LOGIN, json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "12ab"}
    ).status_code == 401


def test_credentials_update_rejects_passwords_over_72_chars(api_context) -> None:
    response = api_context["client"].put(
        "/api/v1/admin/credenciales",
        headers=_admin_headers(api_context),
        json={
            "contrasena_actual_admin": "AdminLigaMX2027!",
            "contrasena_nueva_admin": "Ab1" * 25,
        },
    )
    assert response.status_code == 422


def _admin_headers(context) -> dict[str, str]:
    response = context["client"].post(
        LOGIN, json={"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# --- REF-03: /health comprueba PostgreSQL -----------------------------------


def test_health_reports_database_ok(api_context) -> None:
    response = api_context["client"].get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_returns_503_when_database_is_down(api_context) -> None:
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        response = api_context["client"].get("/health")
    finally:
        app.dependency_overrides[get_db] = previous
    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "unavailable"}
    assert "connection refused" not in response.text


# --- REF-04: API-Football HTTP 200 con `errors` -----------------------------


@pytest.mark.parametrize(
    "errors",
    [
        {"token": "Error/Missing application key. Go to https://www.api-football.com"},
        {"requests": "You have reached the request limit for the day"},
        ["The Season field must contain 4 characters."],
    ],
)
def test_sports_api_errors_field_is_a_controlled_failure(monkeypatch, errors) -> None:
    key = "clave-secreta-de-prueba-1234567890"
    monkeypatch.setenv("SPORTS_API_BASE_URL", "https://v3.football.api-sports.io")
    monkeypatch.setenv("SPORTS_API_KEY", key)
    get_settings.cache_clear()

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"errors": errors, "results": 0, "response": []}

    monkeypatch.setattr(api_deportiva_srv.httpx, "get", lambda *_a, **_k: FakeResponse())
    try:
        with pytest.raises(RuntimeError) as error:
            api_deportiva_srv.fetch_sports_matches()
    finally:
        get_settings.cache_clear()
    message = str(error.value)
    assert message.startswith("API-Football rechazó la consulta: ")
    first = next(iter(errors.values())) if isinstance(errors, dict) else errors[0]
    assert first[:20] in message
    assert key not in message


def test_sports_api_error_never_echoes_the_api_key(monkeypatch) -> None:
    key = "clave-secreta-de-prueba-1234567890"
    monkeypatch.setenv("SPORTS_API_BASE_URL", "https://v3.football.api-sports.io")
    monkeypatch.setenv("SPORTS_API_KEY", key)
    get_settings.cache_clear()

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"errors": {"token": f"Invalid key {key}"}, "response": []}

    monkeypatch.setattr(api_deportiva_srv.httpx, "get", lambda *_a, **_k: FakeResponse())
    monkeypatch.setattr(api_deportiva_srv, "_publish_status", lambda _result: None)
    try:
        result = api_deportiva_srv.sync_matches_detailed(session=None, persist=False)  # type: ignore[arg-type]
    finally:
        get_settings.cache_clear()
    assert result["estado"] == "ERROR"
    assert "API-Football rechazó la consulta" in result["detalle"]
    assert key not in json.dumps(result)
    assert "***" in result["detalle"]
