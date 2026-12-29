"""RN-13 (código por Ida y por Vuelta), RN-22 (desempate de la Final) y RN-18
(avisos Web Push en todas las rondas con una sola aceptación)."""

import json
from datetime import timedelta
from types import ModuleType
from uuid import UUID, uuid4

import httpx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import CodigoRecompensa, Partido, Pronostico, SuscripcionPush
from app.services.api_deportiva_srv import sync_matches_detailed


def _admin_headers(context) -> dict[str, str]:
    login = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _tournament(context, headers, name: str) -> dict[str, UUID]:
    created = context["client"].post(
        "/api/v1/admin/liguilla/torneos", headers=headers, json={"nombre": name}
    )
    assert created.status_code == 201
    body = created.json()
    activated = context["client"].post(
        f"/api/v1/admin/liguilla/torneos/{body['torneo_id']}/activar-ronda",
        headers=headers,
        json={"nombre": "Cuartos de Final", "tipo_fase": "CUARTOS_FINAL"},
    )
    assert activated.status_code == 200
    return {phase["tipo_fase"]: UUID(phase["fase_id"]) for phase in body["fases"]}


def _match(context, phase_id: UUID, home: str, away: str, leg: str, hours: int, *, positions=(1, 8)) -> UUID:
    with context["sessions"].begin() as session:
        match = Partido(
            fase_id=phase_id,
            equipo_local_slug=home,
            equipo_visitante_slug=away,
            posicion_local=positions[0],
            posicion_visitante=positions[1],
            juego_serie=leg,
            fecha_hora_inicio=context["now"] + timedelta(hours=hours),
            habilitado_promocion=True,
        )
        session.add(match)
        session.flush()
        return match.id


def _participant(context, slug: str = "los-peques", token: str | None = None) -> tuple[str, UUID]:
    token = token or str(uuid4())
    accepted = context["client"].post(
        f"/api/v1/publico/{slug}/aceptar-reglas", headers={"X-Browser-Token": token}
    )
    assert accepted.status_code == 201
    return token, UUID(accepted.json()["participante_id"])


def _predict(context, participant_id: UUID, match_id: UUID, score: tuple[int, int]) -> None:
    with context["sessions"].begin() as session:
        session.add(
            Pronostico(
                participante_id=participant_id,
                partido_id=match_id,
                goles_local=score[0],
                goles_visitante=score[1],
            )
        )


def _result(context, headers, match_id: UUID, score: tuple[int, int], **tiebreak) -> httpx.Response:
    return context["client"].put(
        f"/api/v1/admin/partidos/{match_id}/resultado",
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": score[0],
            "goles_visitante_final": score[1],
            **tiebreak,
        },
    )


def _codes(context, participant_id: UUID) -> list[CodigoRecompensa]:
    with context["sessions"]() as session:
        return session.scalars(
            select(CodigoRecompensa)
            .where(CodigoRecompensa.participante_id == participant_id)
            .order_by(CodigoRecompensa.juego_serie)
        ).all()


# --- RN-13: un código en Ida y otro en Vuelta ------------------------------


def test_two_hits_in_the_same_quarterfinal_leg_award_a_single_code(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Ida Única")
    first = _match(context, phases["CUARTOS_FINAL"], "pachuca", "cd-guadalajara", "IDA", 2, positions=(8, 1))
    second = _match(context, phases["CUARTOS_FINAL"], "club-leon", "cruz-azul", "IDA", 3, positions=(7, 2))
    _, participant = _participant(context)
    _predict(context, participant, first, (1, 2))
    _predict(context, participant, second, (0, 0))

    assert _result(context, headers, first, (1, 2)).status_code == 200
    evaluated = _result(context, headers, second, (0, 0))
    assert evaluated.status_code == 200

    codes = _codes(context, participant)
    assert [(code.juego_serie, code.partido_id) for code in codes] == [("IDA", first)]
    with context["sessions"]() as session:
        hits = session.scalar(
            select(func.count()).select_from(Pronostico).where(
                Pronostico.participante_id == participant,
                Pronostico.acertado.is_(True),
            )
        )
    assert hits == 2


def test_hits_in_ida_and_vuelta_of_a_round_award_two_distinct_codes(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Ida y Vuelta")
    ida = _match(context, phases["CUARTOS_FINAL"], "pachuca", "cd-guadalajara", "IDA", 2, positions=(8, 1))
    vuelta = _match(context, phases["CUARTOS_FINAL"], "cd-guadalajara", "pachuca", "VUELTA", 50)
    token, participant = _participant(context)
    _predict(context, participant, ida, (1, 2))
    _predict(context, participant, vuelta, (3, 1))

    assert _result(context, headers, ida, (1, 2)).status_code == 200
    assert _result(context, headers, vuelta, (3, 1)).status_code == 200
    codes = _codes(context, participant)
    assert [code.juego_serie for code in codes] == ["IDA", "VUELTA"]
    assert codes[0].codigo != codes[1].codigo
    assert {code.fase_id for code in codes} == {phases["CUARTOS_FINAL"]}

    for match_id in (ida, vuelta):
        sent = context["client"].post(
            f"/api/v1/admin/partidos/{match_id}/enviar-codigos", headers=headers
        )
        assert sent.status_code == 200
    rounds = context["client"].get(
        "/api/v1/publico/los-peques/recompensas", headers={"X-Browser-Token": token}
    ).json()["rondas"]
    assert [(item["ronda"], item["juego_serie"], item["estado_codigo"]) for item in rounds] == [
        ("Cuartos de Final", "IDA", "VALIDO"),
        ("Cuartos de Final", "VUELTA", "VALIDO"),
    ]
    assert {item["codigo"] for item in rounds} == {code.codigo for code in codes}


def test_missing_every_ida_still_awards_the_vuelta_code(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Solo Vuelta")
    ida = _match(context, phases["SEMIFINAL"], "monterrey", "toluca", "IDA", 2, positions=(4, 1))
    vuelta = _match(context, phases["SEMIFINAL"], "toluca", "monterrey", "VUELTA", 50, positions=(1, 4))
    _, participant = _participant(context, "el-nuevo-milenio")
    _predict(context, participant, ida, (0, 0))
    _predict(context, participant, vuelta, (2, 1))

    assert _result(context, headers, ida, (1, 1)).status_code == 200
    assert _codes(context, participant) == []
    assert _result(context, headers, vuelta, (2, 1)).status_code == 200
    codes = _codes(context, participant)
    assert [(code.juego_serie, code.partido_id) for code in codes] == [("VUELTA", vuelta)]


def test_staff_list_shows_both_leg_codes_masked_and_labelled(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Encargado")
    ida = _match(context, phases["CUARTOS_FINAL"], "pachuca", "cd-guadalajara", "IDA", 2, positions=(8, 1))
    vuelta = _match(context, phases["CUARTOS_FINAL"], "cd-guadalajara", "pachuca", "VUELTA", 50)
    _, participant = _participant(context)
    for match_id, score in ((ida, (1, 2)), (vuelta, (3, 1))):
        _predict(context, participant, match_id, score)
        assert _result(context, headers, match_id, score).status_code == 200
        assert context["client"].post(
            f"/api/v1/admin/partidos/{match_id}/enviar-codigos", headers=headers
        ).status_code == 200

    login = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ENCARGADO", "negocio_slug": "los-peques", "pin": "1234"},
    )
    staff = {"Authorization": f"Bearer {login.json()['access_token']}"}
    listed = context["client"].get("/api/v1/personal/codigos", headers=staff)
    assert listed.status_code == 200
    (winner,) = listed.json()
    assert [(item["ronda"], item["juego_serie"], item["codigo"]) for item in winner["codigos"]] == [
        ("Cuartos de Final", "IDA", "*****"),
        ("Cuartos de Final", "VUELTA", "*****"),
    ]
    for code in _codes(context, participant):
        assert code.codigo not in listed.text


# --- RN-22: tiempo extra y penales de la Final ------------------------------


def _final(context, headers, name: str) -> tuple[UUID, UUID]:
    phases = _tournament(context, headers, name)
    ida = _match(context, phases["FINAL"], "cruz-azul", "toluca", "IDA", 2, positions=(2, 1))
    vuelta = _match(context, phases["FINAL"], "toluca", "cruz-azul", "VUELTA", 50, positions=(1, 2))
    return ida, vuelta


def _bracket_final(context, token: str) -> dict:
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    ).json()
    return bracket, next(tie for tie in bracket["enfrentamientos"] if tie["tipo_fase"] == "FINAL")


def test_final_tied_on_aggregate_is_decided_by_penalties_not_table(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    ida, vuelta = _final(context, headers, "Liguilla Penales")
    token, participant = _participant(context)
    # Pronostica el marcador regular de la Vuelta: debe acertar aunque haya penales.
    _predict(context, participant, vuelta, (2, 2))

    assert _result(context, headers, ida, (1, 1)).status_code == 200
    pending = _result(context, headers, vuelta, (2, 2))
    assert pending.status_code == 200
    bracket, tie = _bracket_final(context, token)
    # Sin penales la tabla NO desempata la Final: Toluca (1°) no es campeón.
    assert tie["clasificado_slug"] is None
    assert bracket["campeon_slug"] is None

    decided = _result(
        context, headers, vuelta, (2, 2),
        goles_local_tiempo_extra=0, goles_visitante_tiempo_extra=0,
        penales_local=4, penales_visitante=5,
    )
    assert decided.status_code == 200
    assert decided.json()["penales_local"] == 4
    assert decided.json()["penales_visitante"] == 5
    assert decided.json()["tiempo_extra"] is True
    assert decided.json()["goles_local_final"] == 2

    bracket, tie = _bracket_final(context, token)
    assert tie["marcador_global"]["goles_equipo_a"] == 3
    assert tie["marcador_global"]["goles_equipo_b"] == 3
    penalties = {tie["equipo_a_slug"]: tie["penales_equipo_a"], tie["equipo_b_slug"]: tie["penales_equipo_b"]}
    assert penalties == {"toluca": 4, "cruz-azul": 5}
    assert tie["definido_por"] == "PENALES"
    assert tie["clasificado_slug"] == "cruz-azul"
    assert bracket["campeon_slug"] == "cruz-azul"

    # Los penales no cambian el marcador evaluado: el 2-2 sigue acertado.
    codes = _codes(context, participant)
    assert [(code.juego_serie, code.estado) for code in codes] == [("VUELTA", "RETENIDO")]


def test_final_extra_time_goal_defines_champion_without_penalties(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    ida, vuelta = _final(context, headers, "Liguilla Tiempo Extra")
    token, _ = _participant(context)
    assert _result(context, headers, ida, (0, 0)).status_code == 200

    rejected = _result(
        context, headers, vuelta, (1, 1),
        goles_local_tiempo_extra=1, goles_visitante_tiempo_extra=0,
        penales_local=3, penales_visitante=2,
    )
    assert rejected.status_code == 422
    assert "tiempo extra ya definió" in rejected.json()["detail"]

    decided = _result(
        context, headers, vuelta, (1, 1),
        goles_local_tiempo_extra=1, goles_visitante_tiempo_extra=0,
    )
    assert decided.status_code == 200
    bracket, tie = _bracket_final(context, token)
    assert tie["definido_por"] == "TIEMPO_EXTRA"
    assert bracket["campeon_slug"] == "toluca"


def test_final_tiebreak_inputs_are_rejected_when_not_applicable(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    ida, vuelta = _final(context, headers, "Liguilla Validaciones")
    penalties = {"penales_local": 5, "penales_visitante": 4}

    early = _result(context, headers, vuelta, (1, 1), **penalties)
    assert early.status_code == 422
    assert "Ida de la Final" in early.json()["detail"]

    assert _result(context, headers, ida, (2, 0), **penalties).status_code == 422
    assert _result(context, headers, ida, (2, 0)).status_code == 200
    not_tied = _result(context, headers, vuelta, (1, 0), **penalties)
    assert not_tied.status_code == 422
    assert "empatado" in not_tied.json()["detail"]
    same = _result(context, headers, vuelta, (2, 0), penales_local=3, penales_visitante=3)
    assert same.status_code == 422


def test_api_football_penalties_and_extra_time_are_mapped_without_touching_score(api_context, monkeypatch) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla API Penales")
    monkeypatch.setenv("SPORTS_API_BASE_URL", "https://api.example.test")
    monkeypatch.setenv("SPORTS_API_KEY", "key")
    get_settings.cache_clear()

    def fixture(fixture_id: int, home: str, away: str, status: str, score: dict, goals: dict, hours: int) -> dict:
        return {
            "fixture": {
                "id": fixture_id,
                "date": (context["now"] + timedelta(hours=hours)).isoformat(),
                "status": {"short": status},
            },
            "league": {"round": "Final"},
            "teams": {"home": {"name": home}, "away": {"name": away}},
            "goals": goals,
            "score": score,
        }

    payload = {
        "response": [
            fixture(9001, "Cruz Azul", "Toluca", "FT", {"fulltime": {"home": 1, "away": 1}}, {"home": 1, "away": 1}, -60),
            fixture(
                9002, "Toluca", "Cruz Azul", "PEN",
                {
                    "fulltime": {"home": 2, "away": 2},
                    "extratime": {"home": 1, "away": 1},
                    "penalty": {"home": 4, "away": 5},
                },
                # API-Football suma el tiempo extra en `goals`.
                {"home": 3, "away": 3},
                -2,
            ),
        ]
    }
    monkeypatch.setattr(
        "app.services.api_deportiva_srv.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            200, json=payload, request=httpx.Request("GET", "https://api.example.test/fixtures")
        ),
    )
    try:
        with context["sessions"]() as session:
            result = sync_matches_detailed(session)
    finally:
        get_settings.cache_clear()
    assert result["estado"] == "EXITO"
    assert result["importados"] == 2

    with context["sessions"]() as session:
        vuelta = session.scalar(select(Partido).where(Partido.api_external_id == "9002"))
        assert vuelta.fase_id == phases["FINAL"]
        assert (vuelta.goles_local_final, vuelta.goles_visitante_final) == (2, 2)
        assert (vuelta.goles_local_tiempo_extra, vuelta.goles_visitante_tiempo_extra) == (1, 1)
        assert (vuelta.penales_local, vuelta.penales_visitante) == (4, 5)
        assert vuelta.tiempo_extra is True
        assert vuelta.estado == "FINALIZADO_RETENIDO"


# --- RN-18: avisos en todas las rondas con una sola aceptación --------------


def _fake_push(monkeypatch) -> list[dict]:
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "public")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "private")
    monkeypatch.setenv("VAPID_CLAIM_EMAIL", "mailto:test@example.invalid")
    get_settings.cache_clear()
    delivered: list[dict] = []
    fake_module = ModuleType("pywebpush")
    fake_module.WebPushException = type("FakeWebPushException", (Exception,), {})
    fake_module.webpush = lambda **kwargs: delivered.append(
        {"endpoint": kwargs["subscription_info"]["endpoint"], **json.loads(kwargs["data"])}
    )
    monkeypatch.setitem(__import__("sys").modules, "pywebpush", fake_module)
    return delivered


def test_one_push_acceptance_covers_every_round_and_leg(api_context, monkeypatch) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Push")
    token, participant = _participant(context)
    subscribed = context["client"].post(
        "/api/v1/publico/los-peques/push/suscribir",
        headers={"X-Browser-Token": token},
        json={"endpoint": "https://fcm.googleapis.com/fcm/send/device", "keys": {"p256dh": "k", "auth": "a"}},
    )
    assert subscribed.status_code == 201
    # Re-sincronizar la misma suscripción (al volver a abrir la página) es idempotente.
    assert context["client"].post(
        "/api/v1/publico/los-peques/push/suscribir",
        headers={"X-Browser-Token": token},
        json={"endpoint": "https://fcm.googleapis.com/fcm/send/device", "keys": {"p256dh": "k2", "auth": "a2"}},
    ).status_code == 201

    legs = [
        (phases["CUARTOS_FINAL"], "IDA", "Cuartos de Final"),
        (phases["CUARTOS_FINAL"], "VUELTA", "Cuartos de Final"),
        (phases["SEMIFINAL"], "IDA", "Semifinal"),
        (phases["SEMIFINAL"], "VUELTA", "Semifinal"),
        (phases["FINAL"], "IDA", "Final"),
        (phases["FINAL"], "VUELTA", "Final"),
    ]
    matches = []
    for index, (phase_id, leg, _) in enumerate(legs):
        match_id = _match(context, phase_id, "atlas", "toluca", leg, 2 + index)
        _predict(context, participant, match_id, (1, 0))
        matches.append(match_id)

    delivered = _fake_push(monkeypatch)
    try:
        for match_id in matches:
            assert _result(context, headers, match_id, (1, 0)).status_code == 200
            assert context["client"].post(
                f"/api/v1/admin/partidos/{match_id}/enviar-codigos", headers=headers
            ).status_code == 200
    finally:
        get_settings.cache_clear()

    results = [item for item in delivered if item["title"] == "Resultado del partido:"]
    releases = [item for item in delivered if item["title"] == "Resultado final y premios:"]
    assert len(results) == len(releases) == 6
    for item, (_, _, round_name) in zip(results, legs):
        assert item["body"].startswith(round_name)
        assert item["endpoint"] == "https://fcm.googleapis.com/fcm/send/device"
    with context["sessions"]() as session:
        assert session.scalar(select(func.count()).select_from(SuscripcionPush)) == 1


def test_same_browser_keeps_notifications_for_both_businesses(api_context, monkeypatch) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Dos Negocios")
    endpoint = "https://fcm.googleapis.com/fcm/send/shared-browser"
    participants = []
    for slug in ("el-nuevo-milenio", "los-peques"):
        token, participant = _participant(context, slug)
        assert context["client"].post(
            f"/api/v1/publico/{slug}/push/suscribir",
            headers={"X-Browser-Token": token},
            json={"endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"}},
        ).status_code == 201
        participants.append((slug, participant))

    match_id = _match(context, phases["CUARTOS_FINAL"], "atlas", "toluca", "IDA", 2)
    for _, participant in participants:
        _predict(context, participant, match_id, (2, 1))
    delivered = _fake_push(monkeypatch)
    try:
        assert _result(context, headers, match_id, (2, 1)).status_code == 200
    finally:
        get_settings.cache_clear()
    # Antes, la segunda suscripción "movía" la fila y El Nuevo Milenio dejaba de recibir avisos.
    assert sorted(item["url"] for item in delivered) == [
        "/p/el-nuevo-milenio?view=history",
        "/p/los-peques?view=history",
    ]


def test_automatic_sync_result_also_notifies(api_context, monkeypatch) -> None:
    context = api_context
    headers = _admin_headers(context)
    phases = _tournament(context, headers, "Liguilla Push Automatico")
    with context["sessions"].begin() as session:
        match = Partido(
            fase_id=phases["CUARTOS_FINAL"],
            api_external_id="auto-cuartos-1",
            equipo_local_slug="atlas",
            equipo_visitante_slug="toluca",
            juego_serie="IDA",
            fecha_hora_inicio=context["now"] - timedelta(hours=2),
            origen_datos="AUTOMATICO",
            habilitado_promocion=True,
        )
        session.add(match)
        session.flush()
        match_id = match.id
    token, participant = _participant(context)
    _predict(context, participant, match_id, (0, 1))
    context["client"].post(
        "/api/v1/publico/los-peques/push/suscribir",
        headers={"X-Browser-Token": token},
        json={"endpoint": "https://fcm.googleapis.com/fcm/send/auto", "keys": {"p256dh": "k", "auth": "a"}},
    )
    delivered = _fake_push(monkeypatch)
    try:
        with context["sessions"]() as session:
            sync_matches_detailed(session, [{
                "external_id": "auto-cuartos-1",
                "fase": "CUARTOS_FINAL",
                "juego_serie": "IDA",
                "equipo_local_slug": "atlas",
                "equipo_visitante_slug": "toluca",
                "fecha_hora_inicio": (context["now"] - timedelta(hours=2)).isoformat(),
                "estado": "FT",
                "goles_local_final": 0,
                "goles_visitante_final": 1,
            }])
    finally:
        get_settings.cache_clear()
    assert [item["title"] for item in delivered] == ["Resultado del partido:"]
    assert delivered[0]["body"].startswith("Cuartos de Final")
