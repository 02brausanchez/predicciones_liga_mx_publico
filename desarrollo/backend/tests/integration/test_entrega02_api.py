from datetime import timedelta
import json
from types import ModuleType, SimpleNamespace
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.timezone import as_mexico_city
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
    SuscripcionPush,
)
from app.services.api_deportiva_srv import sync_matches


def add_match(context, kickoff_delta: timedelta) -> Partido:
    with context["sessions"].begin() as session:
        match = Partido(
            fase_id=context["phase_id"],
            api_external_id=f"external-{uuid4()}",
            equipo_local_slug="club-america",
            equipo_visitante_slug="atlas",
            fecha_hora_inicio=context["now"] + kickoff_delta,
            habilitado_promocion=True,
        )
        session.add(match)
        session.flush()
        session.expunge(match)
    return match


def _admin_token(context) -> str:
    response = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def _headers(context) -> dict[str, str]:
    return {"Authorization": f"Bearer {_admin_token(context)}"}


def _accept(context, slug: str, browser_token: str) -> UUID:
    response = context["client"].post(
        f"/api/v1/publico/{slug}/aceptar-reglas",
        headers={"X-Browser-Token": browser_token},
    )
    assert response.status_code == 201
    return UUID(response.json()["participante_id"])


def _add_prediction(context, match: Partido, slug: str, score=(2, 0)):
    token = str(uuid4())
    participant_id = _accept(context, slug, token)
    with context["sessions"].begin() as session:
        session.add(
            Pronostico(
                participante_id=participant_id,
                partido_id=match.id,
                goles_local=score[0],
                goles_visitante=score[1],
            )
        )
    return token, participant_id


def _admin_matches(context):
    response = context["client"].get(
        "/api/v1/admin/partidos", headers=_headers(context)
    )
    assert response.status_code == 200
    return {item["partido_id"]: item for item in response.json()}


def test_pi02_awards_at_most_one_code_per_business_participant_and_phase(
    api_context,
) -> None:
    context = api_context
    first = add_match(context, timedelta(hours=2))
    second = add_match(context, timedelta(hours=3))
    participants = []
    for slug in ("los-peques", "el-nuevo-milenio"):
        _, participant_id = _add_prediction(context, first, slug)
        _add_prediction(context, second, slug)
        participants.append(participant_id)
    headers = _headers(context)

    for match in (first, second):
        evaluated = context["client"].put(
            f"/api/v1/admin/partidos/{match.id}/resultado",
            headers=headers,
            json={
                "estado": "FINALIZADO_RETENIDO",
                "goles_local_final": 2,
                "goles_visitante_final": 0,
            },
        )
        assert evaluated.status_code == 200
        released = context["client"].post(
            f"/api/v1/admin/partidos/{match.id}/enviar-codigos",
            headers=headers,
        )
        assert released.status_code == 200

    with context["sessions"]() as session:
        for participant_id in participants:
            assert session.scalar(
                select(func.count()).select_from(CodigoRecompensa).where(
                    CodigoRecompensa.participante_id == participant_id,
                    CodigoRecompensa.fase_id == context["phase_id"],
                )
            ) == 1


def test_pi03_correction_replaces_retained_code_and_release_locks_match(
    api_context,
) -> None:
    context = api_context
    match = add_match(context, timedelta(hours=2))
    _, first_winner = _add_prediction(context, match, "los-peques", score=(1, 0))
    _, corrected_winner = _add_prediction(
        context, match, "el-nuevo-milenio", score=(2, 0)
    )
    headers = _headers(context)
    path = f"/api/v1/admin/partidos/{match.id}/resultado"

    assert context["client"].put(
        path,
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 1,
            "goles_visitante_final": 0,
        },
    ).status_code == 200
    with context["sessions"]() as session:
        old_code = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == first_winner
            )
        )
        assert old_code.estado == "RETENIDO"
        old_code_id = old_code.id

    corrected = context["client"].put(
        path,
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 2,
            "goles_visitante_final": 0,
        },
    )
    assert corrected.status_code == 200
    with context["sessions"]() as session:
        assert session.get(CodigoRecompensa, old_code_id) is None
        new_code = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == corrected_winner
            )
        )
        assert new_code.estado == "RETENIDO"
        new_code_id = new_code.id

    released = context["client"].post(
        f"/api/v1/admin/partidos/{match.id}/enviar-codigos", headers=headers
    )
    assert released.status_code == 200
    with context["sessions"]() as session:
        sent = session.get(CodigoRecompensa, new_code_id)
        assert sent.estado == "VALIDO"
        assert sent.fecha_vencimiento - sent.fecha_envio == timedelta(days=7)
        assert session.get(Partido, match.id).estado == "CERRADO_ENVIADO"
    blocked = context["client"].put(
        path,
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 2,
            "goles_visitante_final": 0,
        },
    )
    assert blocked.status_code == 409


def test_pi04_suspended_match_invalidates_predictions_and_cannot_release(
    api_context,
) -> None:
    context = api_context
    match = add_match(context, timedelta(hours=2))
    token, participant_id = _add_prediction(context, match, "los-peques")
    headers = _headers(context)
    response = context["client"].put(
        f"/api/v1/admin/partidos/{match.id}/resultado",
        headers=headers,
        json={"estado": "SUSPENDIDO"},
    )
    assert response.status_code == 200
    assert response.json()["estado"] == "SUSPENDIDO"
    with context["sessions"]() as session:
        prediction = session.scalar(
            select(Pronostico).where(
                Pronostico.participante_id == participant_id
            )
        )
        assert prediction.acertado is False
        assert session.scalar(
            select(func.count()).select_from(CodigoRecompensa)
        ) == 0
    edit_after_suspend = context["client"].put(
        f"/api/v1/publico/los-peques/pronosticos/{match.id}",
        headers={"X-Browser-Token": token},
        json={"goles_local": 1, "goles_visitante": 0},
    )
    assert edit_after_suspend.status_code == 404
    rejected = context["client"].post(
        f"/api/v1/admin/partidos/{match.id}/enviar-codigos", headers=headers
    )
    assert rejected.status_code == 409


def test_pi12_rescheduling_keeps_prediction_and_updates_public_cutoff(
    api_context,
) -> None:
    context = api_context
    match = add_match(context, timedelta(hours=2))
    token, _ = _add_prediction(context, match, "los-peques")
    updated = context["now"] + timedelta(hours=4)
    with context["sessions"]() as session:
        count = sync_matches(
            session,
            [
                {
                    "external_id": match.api_external_id,
                    "fase": "Cuartos de Final",
                    "equipo_local_slug": match.equipo_local_slug,
                    "equipo_visitante_slug": match.equipo_visitante_slug,
                    "fecha_hora_inicio": updated.isoformat(),
                }
            ],
        )
    assert count == 1
    listing = context["client"].get(
        "/api/v1/publico/los-peques/partidos",
        headers={"X-Browser-Token": token},
    )
    assert listing.status_code == 200
    scheduled = next(item for item in listing.json() if item["partido_id"] == str(match.id))
    assert scheduled["fecha_hora_inicio"] == updated.isoformat()
    assert scheduled["fecha_cierre_pronosticos"] == (
        updated - timedelta(minutes=30)
    ).isoformat()
    with context["sessions"]() as session:
        assert session.scalar(
            select(func.count()).select_from(Pronostico).where(
                Pronostico.partido_id == match.id
            )
        ) == 1


def test_pi13_manual_backup_result_survives_external_failure(
    api_context, monkeypatch
) -> None:
    from app.services import api_deportiva_srv

    context = api_context
    headers = _headers(context)

    def unavailable():
        raise httpx.ConnectError(
            "sports feed unavailable",
            request=httpx.Request("GET", "https://sports.example/matches"),
        )

    monkeypatch.setattr(api_deportiva_srv, "fetch_sports_matches", unavailable)
    sync_response = context["client"].post(
        "/api/v1/admin/sincronizar", headers=headers
    )
    assert sync_response.status_code == 200
    assert sync_response.json()["partidos_sincronizados"] == 0

    created = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "equipo_local_slug": "america",
            "equipo_visitante_slug": "atlas",
            "fecha_hora_inicio": (context["now"] + timedelta(hours=2)).isoformat(),
        },
    )
    assert created.status_code == 201
    match_id = created.json()["partido_id"]
    result = context["client"].put(
        f"/api/v1/admin/partidos/{match_id}/resultado",
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 2,
            "goles_visitante_final": 1,
        },
    )
    assert result.status_code == 200
    assert result.json()["origen_datos"] == "MANUAL"


def test_admin_sync_endpoints_report_persisted_controlled_import(
    api_context, monkeypatch
) -> None:
    context = api_context
    headers = _headers(context)
    monkeypatch.setenv("SPORTS_API_BASE_URL", "")
    monkeypatch.setenv("SPORTS_API_URL", "")
    monkeypatch.setenv("SPORTS_API_KEY", "")
    monkeypatch.setenv("API_FOOTBALL_KEY", "")
    get_settings.cache_clear()
    monkeypatch.setattr(
        "app.services.api_deportiva_srv.httpx.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("El modo controlado no debe hacer peticiones HTTP.")
        ),
    )
    with context["sessions"]() as session:
        matches_before = session.scalar(select(func.count()).select_from(Partido))

    probe = context["client"].post(
        "/api/v1/admin/sincronizar-api",
        headers=headers,
        json={"modo_controlado": True},
    )

    assert probe.status_code == 200
    assert probe.json()["estado"] == "EXITO_PRUEBA"
    assert probe.json()["importados"] == 8
    assert probe.json()["modo_prueba"] is True
    assert "8 partidos guardados" in probe.json()["detalle"]

    def controlled_matches(session) -> list[Partido]:
        return session.scalars(
            select(Partido).where(
                Partido.api_external_id.startswith("__liguilla_modo_controlado__")
            )
        ).all()

    with context["sessions"]() as session:
        assert session.scalar(select(func.count()).select_from(Partido)) == matches_before + 8
        first_run = controlled_matches(session)
        assert {match.origen_datos for match in first_run} == {"AUTOMATICO"}
        assert {match.fase_id for match in first_run} == {context["phase_id"]}
        assert sorted(match.juego_serie for match in first_run) == ["IDA"] * 4 + ["VUELTA"] * 4
        clubs = {match.equipo_local_slug for match in first_run}
        assert len(clubs) == 8
        seeds = sorted(
            tuple(sorted((match.posicion_local, match.posicion_visitante)))
            for match in first_run
            if match.juego_serie == "IDA"
        )
        assert seeds == [(1, 8), (2, 7), (3, 6), (4, 5)]
        for match in first_run:
            # El mejor sembrado cierra la serie en casa.
            better_home = match.posicion_local < match.posicion_visitante
            assert better_home == (match.juego_serie == "VUELTA")
            vuelta = next(
                other for other in first_run
                if other.juego_serie != match.juego_serie
                and {other.equipo_local_slug, other.equipo_visitante_slug}
                == {match.equipo_local_slug, match.equipo_visitante_slug}
            )
            if match.juego_serie == "IDA":
                assert as_mexico_city(vuelta.fecha_hora_inicio) > as_mexico_city(match.fecha_hora_inicio)
        kickoffs = [as_mexico_city(match.fecha_hora_inicio) for match in first_run]
        assert len(set(kickoffs)) == 8
        assert all(kickoff > context["now"] for kickoff in kickoffs)
        first_ids = {match.id for match in first_run}
        kept_id = first_run[0].id

    # Repetir la prueba sin pronósticos reemplaza los 8 partidos simulados.
    replaced = context["client"].post(
        "/api/v1/admin/sincronizar-api",
        headers=headers,
        json={"modo_controlado": True},
    )
    assert replaced.status_code == 200
    assert replaced.json()["importados"] == 8
    assert "Se reemplazaron 8" in replaced.json()["detalle"]
    with context["sessions"]() as session:
        second_run = controlled_matches(session)
        assert len(second_run) == 8
        assert not first_ids & {match.id for match in second_run}
        kept_id = second_run[0].id

    # Con un partido simulado en uso y un partido real en la misma Liguilla,
    # la prueba no mezcla nada: pide confirmación y no guarda cambios.
    _add_prediction(context, SimpleNamespace(id=kept_id), "los-peques", score=(1, 0))
    real_match = add_match(context, timedelta(days=3))
    repeated_probe = context["client"].post(
        "/api/v1/admin/sincronizar-api",
        headers=headers,
        json={"modo_controlado": True},
    )
    assert repeated_probe.status_code == 200
    assert repeated_probe.json()["estado"] == "REQUIERE_CONFIRMACION"
    assert repeated_probe.json()["conflicto"]["partidos_automaticos"] == 1
    assert repeated_probe.json()["conflicto"]["partidos_controlados_en_uso"] == 1
    with context["sessions"]() as session:
        assert len(controlled_matches(session)) == 8
        assert kept_id in {match.id for match in controlled_matches(session)}
        assert session.get(Partido, real_match.id) is not None

    status_response = context["client"].get(
        "/api/v1/admin/estado-api", headers=headers
    )
    assert status_response.status_code == 200
    assert status_response.json()["estado"] == "EXITO_PRUEBA"
    assert status_response.json()["ultima_sincronizacion"]
    assert status_response.json()["importados"] == 8


def test_external_sync_reports_missing_configuration_and_connection_failure(
    api_context, monkeypatch
) -> None:
    context = api_context
    headers = _headers(context)
    monkeypatch.setenv("SPORTS_API_BASE_URL", "")
    monkeypatch.setenv("SPORTS_API_URL", "")
    monkeypatch.setenv("SPORTS_API_KEY", "")
    monkeypatch.setenv("API_FOOTBALL_KEY", "")
    get_settings.cache_clear()
    unexpected_request = context["client"].post(
        "/api/v1/admin/sincronizar-api", headers=headers
    )
    assert unexpected_request.status_code == 200
    assert unexpected_request.json()["estado"] == "FALTA_URL"
    assert "SPORTS_API_URL" in unexpected_request.json()["detalle"]

    monkeypatch.setenv("SPORTS_API_URL", "https://no-resuelve.example/v1")
    monkeypatch.setenv("API_FOOTBALL_KEY", "football-test-key")
    get_settings.cache_clear()

    def fail_dns(url, **kwargs):
        raise httpx.ConnectError(
            "[Errno -2] Name or service not known",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("app.services.api_deportiva_srv.httpx.get", fail_dns)
    connection_failure = context["client"].post(
        "/api/v1/admin/sincronizar-api", headers=headers
    )
    get_settings.cache_clear()

    assert connection_failure.status_code == 200
    assert connection_failure.json()["estado"] == "ERROR"
    assert "conexión" in connection_failure.json()["detalle"]
    assert "DNS/Internet" in connection_failure.json()["detalle"]


def test_evaluating_final_result_notifies_only_subscribed_match_participants(
    api_context, monkeypatch
) -> None:
    context = api_context
    match = add_match(context, timedelta(hours=2))
    _, winner_id = _add_prediction(context, match, "los-peques", score=(2, 0))
    _, miss_id = _add_prediction(context, match, "el-nuevo-milenio", score=(0, 0))
    _, unrelated_id = _add_prediction(
        context, add_match(context, timedelta(hours=3)), "los-peques", score=(2, 0)
    )
    with context["sessions"].begin() as session:
        for participant_id, endpoint in (
            (winner_id, "https://fcm.googleapis.com/fcm/send/winner"),
            (miss_id, "https://fcm.googleapis.com/fcm/send/miss"),
            (unrelated_id, "https://fcm.googleapis.com/fcm/send/unrelated"),
        ):
            session.add(
                SuscripcionPush(
                    participante_id=participant_id,
                    endpoint=endpoint,
                    p256dh="p256dh-key",
                    auth="auth-key",
                )
            )

    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    get_settings.cache_clear()
    delivered: list[dict[str, str]] = []
    fake_module = ModuleType("pywebpush")
    fake_module.WebPushException = type("FakeWebPushException", (Exception,), {})
    fake_module.webpush = lambda **kwargs: delivered.append(json.loads(kwargs["data"]))
    monkeypatch.setitem(__import__("sys").modules, "pywebpush", fake_module)
    try:
        evaluated = context["client"].post(
            f"/api/v1/admin/partidos/{match.id}/evaluar",
            headers=_headers(context),
            json={
                "estado": "FINALIZADO_RETENIDO",
                "goles_local_final": 2,
                "goles_visitante_final": 0,
            },
        )
    finally:
        get_settings.cache_clear()

    assert evaluated.status_code == 200
    assert len(delivered) == 2
    assert all(item["title"] == "Resultado del partido:" for item in delivered)
    assert all("(Local) Club América 2 vs 0 Atlas (Visitante)" in item["body"] for item in delivered)
    assert all(item["body"].endswith("Consultar mis predicciones") for item in delivered)
    assert all(item["icon"] == "/logos/notificaciones/resultado-del-partido.png" for item in delivered)
    assert all(item["url"].endswith("?view=history") for item in delivered)


def test_admin_push_probe_sends_to_active_subscriptions(
    api_context, monkeypatch
) -> None:
    context = api_context
    _, participant_id = _add_prediction(
        context, add_match(context, timedelta(hours=2)), "los-peques"
    )
    with context["sessions"].begin() as session:
        session.add(
            SuscripcionPush(
                participante_id=participant_id,
                endpoint="https://fcm.googleapis.com/fcm/send/subscription/1",
                p256dh="p256dh-key",
                auth="auth-key",
            )
        )

    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    get_settings.cache_clear()
    delivered: list[str] = []
    fake_module = ModuleType("pywebpush")
    fake_module.WebPushException = type("FakeWebPushException", (Exception,), {})
    fake_module.webpush = lambda **kwargs: delivered.append(kwargs["data"])
    monkeypatch.setitem(__import__("sys").modules, "pywebpush", fake_module)
    try:
        response = context["client"].post(
            "/api/v1/admin/notificaciones/prueba", headers=_headers(context)
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.json()["estado"] == "EXITO"
    assert response.json()["intentados"] == 1
    assert response.json()["enviados"] == 1
    assert response.json()["fallidos"] == 0
    assert len(delivered) == 1
    assert json.loads(delivered[0])["title"] == "Prueba de notificación Push"


def test_pi15_push_requires_acceptance_and_release_survives_delivery_failure(
    api_context, monkeypatch
) -> None:
    context = api_context
    token = str(uuid4())
    endpoint = "/api/v1/publico/los-peques/push/suscribir"
    payload = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/participant",
        "keys": {"p256dh": "public-key", "auth": "auth-secret"},
    }
    before_acceptance = context["client"].post(
        endpoint, headers={"X-Browser-Token": token}, json=payload
    )
    assert before_acceptance.status_code == 403
    participant_id = _accept(context, "los-peques", token)
    after_acceptance = context["client"].post(
        endpoint, headers={"X-Browser-Token": token}, json=payload
    )
    assert after_acceptance.status_code == 201
    assert after_acceptance.json()["suscrito"] is True

    match = add_match(context, timedelta(hours=2))
    with context["sessions"].begin() as session:
        session.add(
            Pronostico(
                participante_id=participant_id,
                partido_id=match.id,
                goles_local=2,
                goles_visitante=0,
            )
        )
    _, unsubscribed_participant = _add_prediction(
        context, match, "el-nuevo-milenio"
    )
    headers = _headers(context)
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "")
    get_settings.cache_clear()
    evaluated = context["client"].put(
        f"/api/v1/admin/partidos/{match.id}/resultado",
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 2,
            "goles_visitante_final": 0,
        },
    )
    assert evaluated.status_code == 200

    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    get_settings.cache_clear()
    attempted: list[str] = []

    class FakeWebPushException(Exception):
        response = SimpleNamespace(status_code=503)

    def fail_push(**kwargs):
        attempted.append(kwargs["data"])
        raise FakeWebPushException("delivery failed")

    fake_module = ModuleType("pywebpush")
    fake_module.webpush = fail_push
    fake_module.WebPushException = FakeWebPushException
    monkeypatch.setitem(__import__("sys").modules, "pywebpush", fake_module)
    try:
        sent = context["client"].post(
            f"/api/v1/admin/partidos/{match.id}/enviar-codigos",
            headers=headers,
        )
    finally:
        get_settings.cache_clear()

    assert sent.status_code == 200
    assert len(attempted) == 1
    result_notification = json.loads(attempted[0])
    assert result_notification["title"] == "Resultado final y premios:"
    assert "(Local) Club América 2 vs 0 Atlas (Visitante)" in result_notification["body"]
    assert result_notification["body"].endswith("Acertaste: consultar mis predicciones")
    assert result_notification["icon"] == "/logos/notificaciones/resultado-final-y-premios.png"
    with context["sessions"]() as session:
        code = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.participante_id == participant_id
            )
        )
        assert code.estado == "VALIDO"
        assert code.codigo not in attempted[0]
        released_code = code.codigo
        assert session.scalar(
            select(CodigoRecompensa.estado).where(
                CodigoRecompensa.participante_id == unsubscribed_participant
            )
        ) == "VALIDO"
        assert session.scalar(
            select(func.count()).select_from(SuscripcionPush)
        ) == 1
    assert context["client"].get(
        "/api/v1/publico/los-peques/recompensas",
        headers={"X-Browser-Token": token},
    ).json()["codigo"] == released_code


def test_admin_endpoints_require_admin_and_switches_are_independent(
    api_context, monkeypatch
) -> None:
    context = api_context
    client = context["client"]
    monkeypatch.setattr(
        "app.api.v1.admin.now_mexico_city", lambda: context["now"]
    )
    assert client.get("/api/v1/admin/partidos").status_code == 401

    staff_login = client.post(
        "/api/v1/personal/login",
        json={
            "rol": "ENCARGADO",
            "negocio_slug": "los-peques",
            "pin": "1234",
        },
    )
    staff_headers = {
        "Authorization": f"Bearer {staff_login.json()['access_token']}"
    }
    assert client.get(
        "/api/v1/admin/partidos", headers=staff_headers
    ).status_code == 403

    admin_headers = _headers(context)
    businesses = client.get(
        "/api/v1/admin/negocios", headers=admin_headers
    ).json()
    assert len(businesses) == 2
    initial_status = {
        item["negocio_slug"]: item["estado_operativo"] for item in businesses
    }
    assert initial_status == {
        "los-peques": "ABIERTO",
        "el-nuevo-milenio": "ABIERTO",
    }
    changed = client.patch(
        "/api/v1/admin/negocios/los-peques/disponibilidad",
        headers=admin_headers,
        json={"habilitado_manual": False},
    )
    assert changed.status_code == 200
    assert changed.json()["estado_operativo"] == "DESHABILITADO_MANUALMENTE"
    listing = {
        item["negocio_slug"]: item["habilitado_manual"]
        for item in client.get(
            "/api/v1/admin/negocios", headers=admin_headers
        ).json()
    }
    assert listing == {
        "los-peques": False,
        "el-nuevo-milenio": True,
    }
    final_status = {
        item["negocio_slug"]: item["estado_operativo"]
        for item in client.get(
            "/api/v1/admin/negocios", headers=admin_headers
        ).json()
    }
    assert final_status == {
        "los-peques": "DESHABILITADO_MANUALMENTE",
        "el-nuevo-milenio": "ABIERTO",
    }

    monkeypatch.setattr(
        "app.api.v1.admin.now_mexico_city",
        lambda: context["now"].replace(hour=23, minute=30),
    )
    outside_hours = client.patch(
        "/api/v1/admin/negocios/los-peques/disponibilidad",
        headers=admin_headers,
        json={"habilitado_manual": True},
    )
    assert outside_hours.status_code == 200
    assert outside_hours.json()["habilitado_manual"] is True
    assert outside_hours.json()["estado_operativo"] == "CERRADO"
    disabled_outside_hours = client.patch(
        "/api/v1/admin/negocios/los-peques/disponibilidad",
        headers=admin_headers,
        json={"habilitado_manual": False},
    )
    assert disabled_outside_hours.status_code == 200
    assert disabled_outside_hours.json()["habilitado_manual"] is False
    assert (
        disabled_outside_hours.json()["estado_operativo"]
        == "DESHABILITADO_MANUALMENTE"
    )

    match = add_match(context, timedelta(hours=2))
    toggled = client.patch(
        f"/api/v1/admin/partidos/{match.id}/habilitar",
        headers=admin_headers,
        json={"habilitado_promocion": False},
    )
    assert toggled.status_code == 200
    assert toggled.json()["habilitado_promocion"] is False


def test_pi08_admin_updates_pins_and_password_and_unlocks_staff(api_context) -> None:
    context = api_context
    client = context["client"]
    invalid_pin = {
        "rol": "ENCARGADO",
        "negocio_slug": "los-peques",
        "pin": "9999",
    }
    for _ in range(5):
        assert client.post("/api/v1/personal/login", json=invalid_pin).status_code == 401
    assert client.post(
        "/api/v1/personal/login",
        json={**invalid_pin, "pin": "1234"},
    ).status_code == 423

    admin_headers = _headers(context)
    path = "/api/v1/admin/credenciales"
    incorrect_current = client.put(
        path,
        headers=admin_headers,
        json={
            "contrasena_actual_admin": "WrongAdmin2028!",
            "contrasena_nueva_admin": "AdminRotated2028!",
            "pin_los_peques": "2468",
        },
    )
    assert incorrect_current.status_code == 403
    changed = client.put(
        path,
        headers=admin_headers,
        json={
            "contrasena_actual_admin": "AdminLigaMX2027!",
            "contrasena_nueva_admin": "AdminRotated2028!",
            "pin_los_peques": "2468",
            "pin_el_nuevo_milenio": "1357",
        },
    )
    assert changed.status_code == 200
    assert set(changed.json()["credenciales_actualizadas"]) == {
        "ADMINISTRADOR",
        "los-peques",
        "el-nuevo-milenio",
    }

    for credentials in (
        {"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
        {"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"},
    ):
        assert client.post(
            "/api/v1/personal/login", json=credentials
        ).status_code == 401
    assert client.post(
        "/api/v1/personal/login",
        json={"rol": "ADMINISTRADOR", "password": "AdminRotated2028!"},
    ).status_code == 200
    assert client.post(
        "/api/v1/personal/login",
        json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "2468"},
    ).status_code == 200
    assert client.post(
        "/api/v1/personal/login",
        json={
            "rol": "ENCARGADO",
            "negocio_slug": "el-nuevo-milenio",
            "pin": "1357",
        },
    ).status_code == 200


def test_pi09_admin_cannot_enable_regular_season_matches(api_context) -> None:
    context = api_context
    with context["sessions"].begin() as session:
        regular_phase = FaseTorneo(
            nombre="Fase Regular",
            torneo="Apertura 2026",
            orden=0,
            activa=True,
        )
        session.add(regular_phase)
        session.flush()
        regular_match = Partido(
            fase_id=regular_phase.id,
            equipo_local_slug="equipo-a",
            equipo_visitante_slug="equipo-b",
            fecha_hora_inicio=context["now"] + timedelta(hours=4),
            habilitado_promocion=False,
        )
        session.add(regular_match)
        session.flush()
        regular_match_id = regular_match.id

    headers = _headers(context)
    regular = context["client"].patch(
        f"/api/v1/admin/partidos/{regular_match_id}/habilitar",
        headers=headers,
        json={"habilitado_promocion": True},
    )
    assert regular.status_code == 404

    liguilla_match = add_match(context, timedelta(hours=2))
    enabled = context["client"].patch(
        f"/api/v1/admin/partidos/{liguilla_match.id}/habilitar",
        headers=headers,
        json={"habilitado_promocion": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["habilitado_promocion"] is True
