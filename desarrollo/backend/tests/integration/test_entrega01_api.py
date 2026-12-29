from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.seed import seed
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
    UsuarioPersonal,
)


def add_match(context, kickoff_delta: timedelta) -> Partido:
    with context["sessions"].begin() as session:
        match = Partido(
            fase_id=context["phase_id"],
            equipo_local_slug="equipo-local",
            equipo_visitante_slug="equipo-visitante",
            fecha_hora_inicio=context["now"] + kickoff_delta,
            habilitado_promocion=True,
        )
        session.add(match)
        session.flush()
        session.expunge(match)
    return match


def accept_rules(context, slug: str, browser_token: str) -> None:
    response = context["client"].post(
        f"/api/v1/publico/{slug}/aceptar-reglas",
        headers={"X-Browser-Token": browser_token},
    )
    assert response.status_code == 201
    assert response.json()["acepto_reglas"] is True


def test_pi01_accept_forecast_and_overwrite_one_match_only(api_context) -> None:
    context = api_context
    browser_token = str(uuid4())
    first = add_match(context, timedelta(hours=2))
    second = add_match(context, timedelta(hours=3))
    accept_rules(context, "los-peques", browser_token)

    path = f"/api/v1/publico/los-peques/pronosticos/{first.id}"
    headers = {"X-Browser-Token": browser_token}
    assert context["client"].put(
        path,
        headers=headers,
        json={"goles_local": 2, "goles_visitante": 1},
    ).status_code == 200
    updated = context["client"].put(
        path,
        headers=headers,
        json={"goles_local": 3, "goles_visitante": 1},
    )
    assert updated.status_code == 200

    listing = context["client"].get(
        "/api/v1/publico/los-peques/partidos", headers=headers
    )
    assert listing.status_code == 200
    by_id = {item["partido_id"]: item for item in listing.json()}
    assert by_id[str(first.id)]["pronostico_actual"]["goles_local"] == 3
    assert by_id[str(second.id)]["pronostico_actual"] is None
    with context["sessions"]() as session:
        assert session.scalar(
            select(func.count()).select_from(Pronostico)
        ) == 1


def test_pi05_staff_jwt_carries_a_distinct_business_scope(api_context) -> None:
    client = api_context["client"]
    token_claims = []
    for business_slug, pin in (
        ("los-peques", "1234"),
        ("el-nuevo-milenio", "5678"),
    ):
        response = client.post(
            "/api/v1/personal/login",
            json={
                "rol": "ENCARGADO",
                "negocio_slug": business_slug,
                "pin": pin,
            },
        )
        assert response.status_code == 200
        token_claims.append(decode_access_token(response.json()["access_token"]))

    assert token_claims[0]["rol"] == "ENCARGADO"
    assert token_claims[1]["rol"] == "ENCARGADO"
    assert token_claims[0]["negocio_id"] != token_claims[1]["negocio_id"]


def test_pi10_same_anonymous_browser_token_is_scoped_per_business(
    api_context,
) -> None:
    context = api_context
    browser_token = str(uuid4())
    accept_rules(context, "los-peques", browser_token)
    accept_rules(context, "el-nuevo-milenio", browser_token)

    with context["sessions"]() as session:
        participants = session.scalars(
            select(ParticipanteAnonimo).where(
                ParticipanteAnonimo.browser_token == UUID(browser_token)
            )
        ).all()
        assert len(participants) == 2
        assert participants[0].negocio_id != participants[1].negocio_id
        assert set(ParticipanteAnonimo.__table__.columns.keys()).isdisjoint(
            {"nombre", "correo", "telefono", "ip"}
        )


def test_pi11_business_switches_do_not_affect_each_other(api_context) -> None:
    context = api_context
    browser_token = str(uuid4())
    accept_rules(context, "los-peques", browser_token)
    accept_rules(context, "el-nuevo-milenio", browser_token)
    match = add_match(context, timedelta(hours=7, minutes=45))
    with context["sessions"].begin() as session:
        peques = session.scalar(
            select(Negocio).where(Negocio.slug == "los-peques")
        )
        milenio = session.scalar(
            select(Negocio).where(Negocio.slug == "el-nuevo-milenio")
        )
        peques.habilitado_manual = False
        milenio.habilitado_manual = True

    headers = {"X-Browser-Token": browser_token}
    payload = {"goles_local": 0, "goles_visitante": 0}
    denied = context["client"].put(
        f"/api/v1/publico/los-peques/pronosticos/{match.id}",
        headers=headers,
        json=payload,
    )
    allowed = context["client"].put(
        f"/api/v1/publico/el-nuevo-milenio/pronosticos/{match.id}",
        headers=headers,
        json=payload,
    )
    assert denied.status_code == 403
    assert allowed.status_code == 200


def test_pi14_reward_response_includes_business_purchase_details(api_context) -> None:
    context = api_context
    token = str(uuid4())
    accepted = context["client"].post(
        "/api/v1/publico/los-peques/aceptar-reglas",
        headers={"X-Browser-Token": token},
    )
    participant_id = accepted.json()["participante_id"]
    with context["sessions"].begin() as session:
        business = session.scalar(
            select(Negocio).where(Negocio.slug == "los-peques")
        )
        session.add(
            CodigoRecompensa(
                negocio_id=business.id,
                fase_id=context["phase_id"],
                participante_id=UUID(participant_id),
                codigo="6TQJY",
                estado="VALIDO",
            )
        )
    result = context["client"].get(
        "/api/v1/publico/los-peques/recompensas",
        headers={"X-Browser-Token": token},
    )
    assert result.status_code == 200
    assert result.json()["compra_minima"] == "50.00"
    assert result.json()["descripcion_premio"] == "2 paletas"
    assert result.json()["codigo"] == "6TQJY"


def test_pi16_seeded_credentials_are_create_only(
    api_context, monkeypatch
) -> None:
    context = api_context
    with context["sessions"]() as session:
        users = session.scalars(select(UsuarioPersonal)).all()
        assert len(users) == 3
        assert all(
            user.credencial_hash not in {"1234", "5678", "AdminLigaMX2027!"}
            and user.credencial_hash.startswith("$2")
            for user in users
        )

    wrong = context["client"].post(
        "/api/v1/personal/login",
        json={
            "rol": "ENCARGADO",
            "negocio_slug": "los-peques",
            "pin": "9999",
        },
    )
    assert wrong.status_code == 401
    success = context["client"].post(
        "/api/v1/personal/login",
        json={
            "rol": "ENCARGADO",
            "negocio_slug": "los-peques",
            "pin": "1234",
        },
    )
    assert success.status_code == 200
    claims = decode_access_token(success.json()["access_token"])
    assert claims["rol"] == "ENCARGADO"
    assert claims["negocio_id"] == success.json()["negocio_id"]

    admin = context["client"].post(
        "/api/v1/personal/login",
        json={
            "rol": "ADMINISTRADOR",
            "password": "AdminLigaMX2027!",
        },
    )
    assert admin.status_code == 200
    admin_claims = decode_access_token(admin.json()["access_token"])
    assert admin_claims["rol"] == "ADMINISTRADOR"
    assert admin_claims["negocio_id"] is None

    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "AdminRotated2028!")
    monkeypatch.setenv("INITIAL_PIN_LOS_PEQUES", "2468")
    monkeypatch.setenv("INITIAL_PIN_NUEVO_MILENIO", "1357")
    get_settings.cache_clear()
    try:
        seed()
    finally:
        get_settings.cache_clear()

    # RN-19: las credenciales existentes solo cambian desde el panel (RF-19);
    # un nuevo valor inicial en .env no sobrescribe cuentas ya creadas.
    for credentials in (
        {"rol": "ADMINISTRADOR", "password": "AdminRotated2028!"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "2468"},
        {
            "rol": "ENCARGADO",
            "negocio_slug": "el-nuevo-milenio",
            "pin": "1357",
        },
    ):
        assert context["client"].post(
            "/api/v1/personal/login", json=credentials
        ).status_code == 401
    for credentials in (
        {"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"},
        {
            "rol": "ENCARGADO",
            "negocio_slug": "el-nuevo-milenio",
            "pin": "5678",
        },
    ):
        assert context["client"].post(
            "/api/v1/personal/login", json=credentials
        ).status_code == 200


def test_login_temporarily_locks_after_five_failed_attempts(api_context) -> None:
    """PI-08 / SEC-03: 5 fallos seguidos bloquean temporalmente a ese origen."""
    context = api_context
    credentials = {
        "rol": "ENCARGADO",
        "negocio_slug": "los-peques",
        "pin": "9999",
    }
    for _ in range(5):
        response = context["client"].post(
            "/api/v1/personal/login", json=credentials
        )
        assert response.status_code == 401

    blocked = context["client"].post(
        "/api/v1/personal/login",
        json={**credentials, "pin": "1234"},
    )
    assert blocked.status_code == 423
    assert int(blocked.headers["Retry-After"]) > 0
    with context["sessions"]() as session:
        peques_id = session.scalar(
            select(Negocio.id).where(Negocio.slug == "los-peques")
        )
        account = session.scalar(
            select(UsuarioPersonal).where(
                UsuarioPersonal.rol == "ENCARGADO",
                UsuarioPersonal.negocio_id == peques_id,
            )
        )
        assert account.intentos_fallidos == 5
        # El bloqueo es del origen atacante, no de la cuenta: el encargado real
        # puede seguir entrando desde su dispositivo (sin DoS por bloqueo global).
        assert account.bloqueado_hasta is None


def test_prediction_api_rejects_closed_cutoff_and_out_of_range_scores(
    api_context,
) -> None:
    context = api_context
    token = str(uuid4())
    accept_rules(context, "los-peques", token)
    closing_match = add_match(context, timedelta(minutes=30))
    headers = {"X-Browser-Token": token}

    closed = context["client"].put(
        f"/api/v1/publico/los-peques/pronosticos/{closing_match.id}",
        headers=headers,
        json={"goles_local": 1, "goles_visitante": 0},
    )
    assert closed.status_code == 422

    open_match = add_match(context, timedelta(hours=2))
    invalid_score = context["client"].put(
        f"/api/v1/publico/los-peques/pronosticos/{open_match.id}",
        headers=headers,
        json={"goles_local": 16, "goles_visitante": 0},
    )
    assert invalid_score.status_code == 422


def test_history_cleanup_hides_resolved_only_and_requires_prior_acceptance(
    api_context,
) -> None:
    context = api_context
    token = str(uuid4())
    headers = {"X-Browser-Token": token}
    gated = context["client"].get(
        "/api/v1/publico/los-peques/partidos", headers=headers
    )
    assert gated.status_code == 403
    accept_rules(context, "los-peques", token)
    resolved_match = add_match(context, timedelta(hours=2))
    pending_match = add_match(context, timedelta(hours=3))

    with context["sessions"].begin() as session:
        participant = session.scalar(
            select(ParticipanteAnonimo).where(
                ParticipanteAnonimo.browser_token == UUID(token)
            )
        )
        session.get(Partido, resolved_match.id).estado = "CERRADO_ENVIADO"
        session.add_all(
            [
                Pronostico(
                    participante_id=participant.id,
                    partido_id=resolved_match.id,
                    goles_local=1,
                    goles_visitante=0,
                    acertado=False,
                ),
                Pronostico(
                    participante_id=participant.id,
                    partido_id=pending_match.id,
                    goles_local=0,
                    goles_visitante=0,
                ),
            ]
        )

    hidden = context["client"].delete(
        "/api/v1/publico/los-peques/historial", headers=headers
    )
    assert hidden.status_code == 200
    assert hidden.json()["pronosticos_ocultos"] == 1
    history = context["client"].get(
        "/api/v1/publico/los-peques/historial", headers=headers
    )
    assert history.status_code == 200
    assert [item["partido_id"] for item in history.json()["pronosticos"]] == [
        str(pending_match.id)
    ]


def test_history_cleanup_keeps_correct_predictions_visible_by_round(api_context) -> None:
    context = api_context
    token = str(uuid4())
    accept_rules(context, "los-peques", token)
    correct_match = add_match(context, timedelta(hours=2))
    failed_match = add_match(context, timedelta(hours=3))

    with context["sessions"].begin() as session:
        phase = session.get(FaseTorneo, context["phase_id"])
        phase.tipo_fase = "CUARTOS_FINAL"
        participant = session.scalar(
            select(ParticipanteAnonimo).where(
                ParticipanteAnonimo.browser_token == UUID(token)
            )
        )
        session.get(Partido, correct_match.id).estado = "CERRADO_ENVIADO"
        session.get(Partido, failed_match.id).estado = "CERRADO_ENVIADO"
        session.add_all(
            [
                Pronostico(
                    participante_id=participant.id,
                    partido_id=correct_match.id,
                    goles_local=2,
                    goles_visitante=1,
                    acertado=True,
                ),
                Pronostico(
                    participante_id=participant.id,
                    partido_id=failed_match.id,
                    goles_local=0,
                    goles_visitante=1,
                    acertado=False,
                ),
            ]
        )

    response = context["client"].delete(
        "/api/v1/publico/los-peques/historial", headers={"X-Browser-Token": token}
    )
    assert response.status_code == 200
    assert response.json()["pronosticos_ocultos"] == 1

    history = context["client"].get(
        "/api/v1/publico/los-peques/historial?ronda=CUARTOS_FINAL",
        headers={"X-Browser-Token": token},
    )
    assert history.status_code == 200
    assert [item["partido_id"] for item in history.json()["pronosticos"]] == [
        str(correct_match.id)
    ]
    assert history.json()["pronosticos"][0]["acertado"] is True


def test_public_matches_include_upcoming_fixtures_without_enabling_predictions(
    api_context,
) -> None:
    context = api_context
    token = str(uuid4())
    accept_rules(context, "los-peques", token)
    enabled_match = add_match(context, timedelta(hours=2))
    with context["sessions"].begin() as session:
        upcoming_match = Partido(
            fase_id=context["phase_id"],
            equipo_local_slug="necaxa",
            equipo_visitante_slug="atletico-san-luis",
            fecha_hora_inicio=context["now"] + timedelta(hours=4),
            habilitado_promocion=False,
        )
        session.add(upcoming_match)
        session.flush()
        upcoming_match_id = upcoming_match.id

    response = context["client"].get(
        "/api/v1/publico/los-peques/partidos",
        headers={"X-Browser-Token": token},
    )

    assert response.status_code == 200
    matches = {item["partido_id"]: item for item in response.json()}
    assert matches[str(enabled_match.id)]["habilitado_promocion"] is True
    assert matches[str(upcoming_match_id)]["habilitado_promocion"] is False
    assert matches[str(upcoming_match_id)]["pronostico_actual"] is None


def test_history_includes_final_score_and_pending_match_state(api_context) -> None:
    context = api_context
    token = str(uuid4())
    accept_rules(context, "los-peques", token)
    finished_match = add_match(context, timedelta(hours=2))
    pending_match = add_match(context, timedelta(hours=3))

    with context["sessions"].begin() as session:
        participant = session.scalar(
            select(ParticipanteAnonimo).where(
                ParticipanteAnonimo.browser_token == UUID(token)
            )
        )
        finished = session.get(Partido, finished_match.id)
        finished.estado = "FINALIZADO_RETENIDO"
        finished.goles_local_final = 2
        finished.goles_visitante_final = 1
        session.add_all(
            [
                Pronostico(
                    participante_id=participant.id,
                    partido_id=finished_match.id,
                    goles_local=2,
                    goles_visitante=1,
                    acertado=True,
                ),
                Pronostico(
                    participante_id=participant.id,
                    partido_id=pending_match.id,
                    goles_local=0,
                    goles_visitante=0,
                ),
            ]
        )

    response = context["client"].get(
        "/api/v1/publico/los-peques/historial",
        headers={"X-Browser-Token": token},
    )

    assert response.status_code == 200
    history = {item["partido_id"]: item for item in response.json()["pronosticos"]}
    assert history[str(finished_match.id)]["goles_local_final"] == 2
    assert history[str(finished_match.id)]["goles_visitante_final"] == 1
    assert history[str(finished_match.id)]["estado_partido"] == "FINALIZADO_RETENIDO"
    assert history[str(pending_match.id)]["goles_local_final"] is None
    assert history[str(pending_match.id)]["goles_visitante_final"] is None
    assert history[str(pending_match.id)]["estado_partido"] == "PROGRAMADO"
