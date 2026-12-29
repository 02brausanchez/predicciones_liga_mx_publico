"""El seed es create-only: los cambios hechos con RF-19 sobreviven a reinicios."""

from datetime import timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.timezone import as_mexico_city, now_mexico_city
from app.models import Negocio, UsuarioPersonal
from app.seed import seed

LOGIN = "/api/v1/personal/login"


def _admin_headers(client, password: str) -> dict[str, str]:
    response = client.post(LOGIN, json={"rol": "ADMINISTRADOR", "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _staff_account(session, slug: str) -> UsuarioPersonal:
    business_id = session.scalar(select(Negocio.id).where(Negocio.slug == slug))
    return session.scalar(
        select(UsuarioPersonal).where(
            UsuarioPersonal.rol == "ENCARGADO",
            UsuarioPersonal.negocio_id == business_id,
        )
    )


def test_credentials_changed_via_admin_persist_after_reseed(api_context) -> None:
    client = api_context["client"]
    changed = client.put(
        "/api/v1/admin/credenciales",
        headers=_admin_headers(client, "AdminLigaMX2027!"),
        json={
            "contrasena_actual_admin": "AdminLigaMX2027!",
            "contrasena_nueva_admin": "AdminPersiste2029",
            "pin_los_peques": "4826",
            "pin_el_nuevo_milenio": "3917",
        },
    )
    assert changed.status_code == 200

    # Simula el reinicio del contenedor: el CMD vuelve a ejecutar `python -m app.seed`
    # con los mismos valores iniciales del .env.
    seed()
    seed()

    with api_context["sessions"]() as session:
        assert len(session.scalars(select(UsuarioPersonal)).all()) == 3

    for old in (
        {"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"},
        {"rol": "ENCARGADO", "negocio_slug": "el-nuevo-milenio", "pin": "5678"},
    ):
        assert client.post(LOGIN, json=old).status_code == 401
    for new in (
        {"rol": "ADMINISTRADOR", "password": "AdminPersiste2029"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "4826"},
        {"rol": "ENCARGADO", "negocio_slug": "el-nuevo-milenio", "pin": "3917"},
    ):
        assert client.post(LOGIN, json=new).status_code == 200


def test_reseed_does_not_reset_lockout_state_or_hash(api_context, monkeypatch) -> None:
    sessions = api_context["sessions"]
    # personal_srv usa la hora real (no la fija de las pruebas) para el bloqueo.
    locked_until = now_mexico_city() + timedelta(minutes=15)
    with sessions.begin() as session:
        account = _staff_account(session, "los-peques")
        account.intentos_fallidos = 30
        account.bloqueado_hasta = locked_until

    with sessions() as session:
        hash_before = _staff_account(session, "los-peques").credencial_hash

    # Aunque el .env cambie, una cuenta existente no se toca.
    monkeypatch.setenv("INITIAL_PIN_LOS_PEQUES", "8080")
    get_settings.cache_clear()
    seed()

    with sessions() as session:
        after = _staff_account(session, "los-peques")
        assert after.credencial_hash == hash_before
        assert after.intentos_fallidos == 30
        assert abs(
            (as_mexico_city(after.bloqueado_hasta) - locked_until).total_seconds()
        ) < 1

    assert api_context["client"].post(
        LOGIN, json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"}
    ).status_code == 423
