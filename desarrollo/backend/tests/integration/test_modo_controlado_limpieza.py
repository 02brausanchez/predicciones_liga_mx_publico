"""Modo controlado aislado (Cuartos → Semifinal → Final), borrado de la
Liguilla activa, purga de datos de prueba y lista del encargado por Liguilla."""

from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select

from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
)
from app.services.modo_controlado_srv import (
    CONTROLLED_EXTERNAL_PREFIX,
    CONTROLLED_TOURNAMENT_PREFIX,
)

SYNC = "/api/v1/admin/sincronizar-api"


def _admin(context) -> dict[str, str]:
    login = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _staff(context, slug: str = "los-peques", pin: str = "1234") -> dict[str, str]:
    login = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ENCARGADO", "negocio_slug": slug, "pin": pin},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _tournament(context, headers, name: str) -> dict:
    created = context["client"].post(
        "/api/v1/admin/liguilla/torneos", headers=headers, json={"nombre": name}
    )
    assert created.status_code == 201
    body = created.json()
    _activate(context, headers, body["torneo_id"])
    return body


def _activate(context, headers, tournament_id: str, kind: str = "CUARTOS_FINAL") -> None:
    activated = context["client"].post(
        f"/api/v1/admin/liguilla/torneos/{tournament_id}/activar-ronda",
        headers=headers,
        json={"nombre": kind, "tipo_fase": kind},
    )
    assert activated.status_code == 200


def _manual_match(context, headers, phase_id: str, home="club-america", away="atlas") -> str:
    created = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "fase_id": phase_id,
            "equipo_local_slug": home,
            "equipo_visitante_slug": away,
            "posicion_local": 1,
            "posicion_visitante": 8,
            "fecha_hora_inicio": (context["now"] + timedelta(days=2)).isoformat(),
            "juego_serie": "IDA",
            "habilitado_promocion": True,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["partido_id"]


def _controlled(session, tournament: str | None = None) -> list[Partido]:
    statement = select(Partido).where(
        Partido.api_external_id.startswith(CONTROLLED_EXTERNAL_PREFIX)
    )
    if tournament is not None:
        statement = statement.join(FaseTorneo, FaseTorneo.id == Partido.fase_id).where(
            FaseTorneo.torneo == tournament
        )
    return list(session.scalars(statement))


def _active_tournament(context) -> str | None:
    with context["sessions"]() as session:
        phase = session.scalar(select(FaseTorneo).where(FaseTorneo.activa.is_(True)))
        return phase.torneo if phase else None


def _result(context, headers, match_id, home: int, away: int, **extra) -> None:
    saved = context["client"].put(
        f"/api/v1/admin/partidos/{match_id}/resultado",
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": home,
            "goles_visitante_final": away,
            **extra,
        },
    )
    assert saved.status_code == 200, saved.text


def _leg(session, kind: str, best: int, worst: int, leg: str) -> Partido:
    """Partido simulado por posiciones de la serie (best = mejor sembrado)."""
    for match in session.scalars(
        select(Partido)
        .join(FaseTorneo, FaseTorneo.id == Partido.fase_id)
        .where(
            FaseTorneo.tipo_fase == kind,
            Partido.juego_serie == leg,
            Partido.api_external_id.startswith(CONTROLLED_EXTERNAL_PREFIX),
        )
    ):
        if {match.posicion_local, match.posicion_visitante} == {best, worst}:
            return match
    raise AssertionError(f"No existe {kind} {best}v{worst} {leg}")


def _accept(context, slug="los-peques") -> tuple[str, UUID]:
    token = str(uuid4())
    accepted = context["client"].post(
        f"/api/v1/publico/{slug}/aceptar-reglas", headers={"X-Browser-Token": token}
    )
    assert accepted.status_code == 201
    return token, UUID(accepted.json()["participante_id"])


def test_controlled_mode_never_mixes_with_a_manual_liguilla(api_context) -> None:
    context = api_context
    headers = _admin(context)
    manual = _tournament(context, headers, "Liguilla manual")
    quarter_id = next(
        phase["fase_id"] for phase in manual["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL"
    )
    manual_match = _manual_match(context, headers, quarter_id)

    blocked = context["client"].post(SYNC, headers=headers, json={"modo_controlado": True})
    assert blocked.status_code == 200
    assert blocked.json()["estado"] == "REQUIERE_CONFIRMACION"
    assert blocked.json()["conflicto"]["partidos_manuales"] == 1
    with context["sessions"]() as session:
        assert _controlled(session) == []

    dedicated = context["client"].post(
        SYNC,
        headers=headers,
        json={"modo_controlado": True, "estrategia": "CREAR_LIGUILLA_PRUEBA"},
    )
    assert dedicated.status_code == 200
    assert dedicated.json()["estado"] == "EXITO_PRUEBA"
    assert dedicated.json()["importados"] == 8
    test_tournament = _active_tournament(context)
    assert test_tournament.startswith(CONTROLLED_TOURNAMENT_PREFIX)
    assert test_tournament in dedicated.json()["detalle"]
    with context["sessions"]() as session:
        assert len(_controlled(session, test_tournament)) == 8
        assert _controlled(session, "Liguilla manual") == []
        assert session.get(Partido, UUID(manual_match)) is not None

    token, _ = _accept(context)
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    )
    assert bracket.json()["torneo"] == test_tournament
    assert len(bracket.json()["enfrentamientos"]) == 4

    # La Liguilla manual puede limpiarse con confirmación explícita.
    _activate(context, headers, manual["torneo_id"])
    cleaned = context["client"].post(
        SYNC,
        headers=headers,
        json={"modo_controlado": True, "estrategia": "LIMPIAR_LIGUILLA"},
    )
    assert cleaned.json()["estado"] == "EXITO_PRUEBA"
    assert "Se limpiaron" in cleaned.json()["detalle"]
    with context["sessions"]() as session:
        assert session.get(Partido, UUID(manual_match)) is None
        assert len(_controlled(session, "Liguilla manual")) == 8
        assert len(_controlled(session, test_tournament)) == 8


def test_public_bracket_never_stacks_more_than_four_quarterfinal_series(api_context) -> None:
    context = api_context
    headers = _admin(context)
    tournament = _tournament(context, headers, "Liguilla heredada")
    quarter_id = UUID(next(
        phase["fase_id"] for phase in tournament["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL"
    ))
    clubs = [
        "club-america", "atlas", "cruz-azul", "toluca", "pachuca", "monterrey",
        "necaxa", "club-leon", "puebla", "santos-laguna", "pumas-unam", "tigres-uanl",
        "cd-guadalajara", "queretaro-fc", "mazatlan-fc", "fc-juarez",
    ]
    with context["sessions"].begin() as session:
        for index, (best, worst) in enumerate(((1, 8), (2, 7), (3, 6), (4, 5)) * 2):
            controlled = index >= 4
            session.add(Partido(
                fase_id=quarter_id,
                api_external_id=f"{CONTROLLED_EXTERNAL_PREFIX}:x:{index}" if controlled else None,
                origen_datos="AUTOMATICO" if controlled else "MANUAL",
                equipo_local_slug=clubs[index * 2],
                equipo_visitante_slug=clubs[index * 2 + 1],
                posicion_local=best,
                posicion_visitante=worst,
                juego_serie="IDA",
                fecha_hora_inicio=context["now"] + timedelta(days=1, hours=index),
            ))

    token, _ = _accept(context)
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    ).json()
    quarters = [tie for tie in bracket["enfrentamientos"] if tie["tipo_fase"] == "CUARTOS_FINAL"]
    assert len(quarters) == 4
    shown = {tie["equipo_a_slug"] for tie in quarters} | {tie["equipo_b_slug"] for tie in quarters}
    assert shown == set(clubs[:8])
    assert len(bracket["partidos"]) == 4


def test_delete_active_liguilla_requires_explicit_confirmation(api_context) -> None:
    context = api_context
    headers = _admin(context)
    tournament = _tournament(context, headers, "Liguilla a borrar")
    quarter_id = next(
        phase["fase_id"] for phase in tournament["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL"
    )
    match_id = UUID(_manual_match(context, headers, quarter_id))
    _, participant_id = _accept(context)
    with context["sessions"].begin() as session:
        business = session.scalar(select(Negocio).where(Negocio.slug == "los-peques"))
        session.add(Pronostico(participante_id=participant_id, partido_id=match_id, goles_local=1, goles_visitante=0))
        session.add(CodigoRecompensa(
            negocio_id=business.id,
            fase_id=UUID(quarter_id),
            partido_id=match_id,
            participante_id=participant_id,
            juego_serie="IDA",
            codigo="ABCDE",
            estado="VALIDO",
            fecha_envio=context["now"],
            fecha_vencimiento=context["now"] + timedelta(days=7),
        ))

    url = f"/api/v1/admin/liguilla/torneos/{tournament['torneo_id']}"
    assert context["client"].delete(url, headers=headers).status_code == 409
    deleted = context["client"].delete(f"{url}?incluir_activa=true", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {
        "torneo": "Liguilla a borrar",
        "fases_eliminadas": 3,
        "partidos_eliminados": 1,
        "pronosticos_eliminados": 1,
        "codigos_eliminados": 1,
        "era_activa": True,
    }
    assert context["client"].get("/api/v1/admin/fases/activa", headers=headers).json() is None
    names = [item["nombre"] for item in context["client"].get(
        "/api/v1/admin/liguilla/torneos", headers=headers
    ).json()]
    assert "Liguilla a borrar" not in names
    with context["sessions"]() as session:
        assert session.scalar(select(CodigoRecompensa.id)) is None
    # Queda lista para crear y activar otra sin registros viejos.
    _tournament(context, headers, "Liguilla nueva")
    assert _active_tournament(context) == "Liguilla nueva"


def test_staff_list_and_context_follow_the_active_liguilla(api_context) -> None:
    context = api_context
    headers = _admin(context)
    first = _tournament(context, headers, "Liguilla A")
    quarter_id = next(
        phase["fase_id"] for phase in first["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL"
    )
    match_id = UUID(_manual_match(context, headers, quarter_id))
    _, participant_id = _accept(context)
    with context["sessions"].begin() as session:
        business = session.scalar(select(Negocio).where(Negocio.slug == "los-peques"))
        session.add(CodigoRecompensa(
            negocio_id=business.id,
            fase_id=UUID(quarter_id),
            partido_id=match_id,
            participante_id=participant_id,
            juego_serie="IDA",
            codigo="FGHJK",
            estado="VALIDO",
            fecha_envio=context["now"],
            fecha_vencimiento=context["now"] + timedelta(days=7),
        ))
    staff = _staff(context)

    first_context = context["client"].get("/api/v1/personal/contexto", headers=staff).json()
    assert first_context["torneo"] == "Liguilla A"
    assert first_context["ronda_activa"] == "CUARTOS_FINAL"
    assert first_context["fase_activa_id"] == quarter_id
    assert len(context["client"].get("/api/v1/personal/codigos", headers=staff).json()) == 1

    second = _tournament(context, headers, "Liguilla B")
    second_context = context["client"].get("/api/v1/personal/contexto", headers=staff).json()
    assert second_context["torneo"] == "Liguilla B"
    assert second_context["torneo_id"] != first_context["torneo_id"]
    assert context["client"].get("/api/v1/personal/codigos", headers=staff).json() == []
    assert context["client"].get("/api/v1/personal/codigos/offline", headers=staff).json() == []

    context["client"].delete(
        f"/api/v1/admin/liguilla/torneos/{second['torneo_id']}?incluir_activa=true",
        headers=headers,
    )
    empty = context["client"].get("/api/v1/personal/contexto", headers=staff).json()
    assert empty["torneo_id"] is None
    assert context["client"].get("/api/v1/personal/codigos", headers=staff).json() == []


def test_controlled_mode_runs_quarterfinals_semifinals_and_final(api_context) -> None:
    context = api_context
    headers = _admin(context)
    _tournament(context, headers, "Liguilla simulada")
    started = context["client"].post(SYNC, headers=headers, json={"modo_controlado": True})
    assert started.json()["estado"] == "EXITO_PRUEBA"
    assert started.json()["importados"] == 8

    status = context["client"].get("/api/v1/admin/modo-controlado/estado", headers=headers).json()
    assert status["es_controlada"] is True
    assert status["siguiente_paso"] == "SEMIFINAL"
    assert status["puede_avanzar"] is False
    assert "Faltan 8" in status["motivo"]
    assert context["client"].post(
        "/api/v1/admin/modo-controlado/avanzar", headers=headers
    ).status_code == 409

    # (best, worst): (marcador Ida con el peor de local, marcador Vuelta con el mejor de local)
    quarter_scores = {
        (1, 8): ((2, 0), (0, 0)),  # avanza el 8° por global
        (2, 7): ((0, 1), (1, 1)),  # avanza el 2°
        (3, 6): ((0, 0), (0, 2)),  # avanza el 6°
        (4, 5): ((1, 0), (1, 0)),  # global 1-1: avanza el 4° por posición
    }
    with context["sessions"]() as session:
        quarter_legs = {
            (seeds, leg): _leg(session, "CUARTOS_FINAL", *seeds, leg).id
            for seeds in quarter_scores
            for leg in ("IDA", "VUELTA")
        }
    for seeds, (ida, vuelta) in quarter_scores.items():
        _result(context, headers, quarter_legs[(seeds, "IDA")], *ida)
        _result(context, headers, quarter_legs[(seeds, "VUELTA")], *vuelta)

    status = context["client"].get("/api/v1/admin/modo-controlado/estado", headers=headers).json()
    assert status["puede_avanzar"] is True
    semis = context["client"].post("/api/v1/admin/modo-controlado/avanzar", headers=headers)
    assert semis.status_code == 200, semis.text
    assert semis.json()["importados"] == 4
    assert "2° vs 8°, 4° vs 6°" in semis.json()["detalle"]
    with context["sessions"]() as session:
        active = session.scalar(select(FaseTorneo).where(FaseTorneo.activa.is_(True)))
        assert active.tipo_fase == "SEMIFINAL"
        semi_matches = list(session.scalars(select(Partido).where(Partido.fase_id == active.id)))
        assert {match.origen_datos for match in semi_matches} == {"AUTOMATICO"}
        pairs = {
            tuple(sorted((match.posicion_local, match.posicion_visitante)))
            for match in semi_matches
        }
        assert pairs == {(2, 8), (4, 6)}
        for match in semi_matches:
            assert (match.posicion_local < match.posicion_visitante) == (match.juego_serie == "VUELTA")
        semi_legs = {
            (seeds, leg): _leg(session, "SEMIFINAL", *seeds, leg).id
            for seeds in ((2, 8), (4, 6))
            for leg in ("IDA", "VUELTA")
        }
    assert context["client"].post(
        "/api/v1/admin/modo-controlado/avanzar", headers=headers
    ).status_code == 409

    _result(context, headers, semi_legs[((2, 8), "IDA")], 0, 0)
    _result(context, headers, semi_legs[((2, 8), "VUELTA")], 1, 0)  # avanza el 2°
    _result(context, headers, semi_legs[((4, 6), "IDA")], 3, 0)  # el 6° de local
    _result(context, headers, semi_legs[((4, 6), "VUELTA")], 0, 0)  # avanza el 6°

    final = context["client"].post("/api/v1/admin/modo-controlado/avanzar", headers=headers)
    assert final.status_code == 200, final.text
    assert final.json()["importados"] == 2
    assert "2° vs 6°" in final.json()["detalle"]
    with context["sessions"]() as session:
        final_ida = _leg(session, "FINAL", 2, 6, "IDA")
        final_vuelta = _leg(session, "FINAL", 2, 6, "VUELTA")
        assert final_ida.posicion_local == 6 and final_vuelta.posicion_local == 2
        champion_slug = final_ida.equipo_local_slug  # el 6° juega la Ida en casa

    _result(context, headers, final_ida.id, 1, 1)
    # Final empatada sin penales: nadie gana por posición en la tabla.
    _result(context, headers, final_vuelta.id, 2, 2)
    token, _ = _accept(context)
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    ).json()
    final_tie = next(tie for tie in bracket["enfrentamientos"] if tie["tipo_fase"] == "FINAL")
    assert final_tie["clasificado_slug"] is None
    assert bracket["campeon_slug"] is None

    # Penales en la Vuelta (local = 2°): 3-4, campeón el 6°.
    _result(
        context, headers, final_vuelta.id, 2, 2,
        goles_local_tiempo_extra=0, goles_visitante_tiempo_extra=0,
        penales_local=3, penales_visitante=4,
    )
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    ).json()
    assert [tie["tipo_fase"] for tie in bracket["enfrentamientos"]] == (
        ["CUARTOS_FINAL"] * 4 + ["SEMIFINAL"] * 2 + ["FINAL"]
    )
    final_tie = next(tie for tie in bracket["enfrentamientos"] if tie["tipo_fase"] == "FINAL")
    assert final_tie["definido_por"] == "PENALES"
    assert bracket["campeon_slug"] == champion_slug
    penalties = {
        final_tie["equipo_a_slug"]: final_tie["penales_equipo_a"],
        final_tie["equipo_b_slug"]: final_tie["penales_equipo_b"],
    }
    assert penalties[champion_slug] == 4
    status = context["client"].get("/api/v1/admin/modo-controlado/estado", headers=headers).json()
    assert status["siguiente_paso"] is None
    assert status["campeon_slug"] == champion_slug


def test_final_penalties_work_when_return_leg_keeps_the_same_home_team(api_context) -> None:
    """Modo manual: la Vuelta capturada sin invertir la localía también se
    reconoce como serie y habilita los penales con el global orientado."""
    context = api_context
    headers = _admin(context)
    tournament = _tournament(context, headers, "Final manual")
    final_id = next(phase["fase_id"] for phase in tournament["fases"] if phase["tipo_fase"] == "FINAL")
    _activate(context, headers, tournament["torneo_id"], "FINAL")
    with context["sessions"].begin() as session:
        legs = []
        for leg, hours in (("IDA", 24), ("VUELTA", 96)):
            match = Partido(
                fase_id=UUID(final_id),
                origen_datos="MANUAL",
                equipo_local_slug="toluca",
                equipo_visitante_slug="atlas",
                posicion_local=1,
                posicion_visitante=2,
                juego_serie=leg,
                fecha_hora_inicio=context["now"] + timedelta(hours=hours),
            )
            session.add(match)
            session.flush()
            legs.append(match.id)
    _result(context, headers, legs[0], 2, 1)  # Toluca 2-1 Atlas
    rejected = context["client"].put(
        f"/api/v1/admin/partidos/{legs[1]}/resultado",
        headers=headers,
        json={"goles_local_final": 2, "goles_visitante_final": 1, "penales_local": 4, "penales_visitante": 3},
    )
    assert rejected.status_code == 422  # global 4-2: no hay empate
    _result(context, headers, legs[1], 0, 1, penales_local=5, penales_visitante=4)  # global 2-2
    token, _ = _accept(context)
    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": token}
    ).json()
    assert bracket["campeon_slug"] == "toluca"


def test_purge_removes_dedicated_test_liguillas_and_simulated_matches(api_context) -> None:
    context = api_context
    headers = _admin(context)
    manual = _tournament(context, headers, "Liguilla real")
    quarter_id = next(
        phase["fase_id"] for phase in manual["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL"
    )
    real_match = UUID(_manual_match(context, headers, quarter_id))
    created = context["client"].post(
        SYNC, headers=headers, json={"modo_controlado": True, "estrategia": "CREAR_LIGUILLA_PRUEBA"}
    )
    assert created.json()["importados"] == 8
    with context["sessions"]() as session:
        simulated = _controlled(session)[0].id
    _, participant_id = _accept(context)
    with context["sessions"].begin() as session:
        session.add(Pronostico(participante_id=participant_id, partido_id=simulated, goles_local=0, goles_visitante=0))

    assert context["client"].post(
        "/api/v1/admin/pruebas/purgar", headers=headers, json={}
    ).status_code == 422
    purged = context["client"].post(
        "/api/v1/admin/pruebas/purgar", headers=headers, json={"confirmar": True}
    )
    assert purged.status_code == 200
    assert purged.json() == {
        "liguillas_eliminadas": 1,
        "partidos_eliminados": 8,
        "pronosticos_eliminados": 1,
        "codigos_eliminados": 0,
    }
    with context["sessions"]() as session:
        assert _controlled(session) == []
        assert session.get(Partido, real_match) is not None
        assert not session.scalar(
            select(FaseTorneo.id).where(FaseTorneo.torneo.startswith(CONTROLLED_TOURNAMENT_PREFIX))
        )
        assert session.scalar(select(ParticipanteAnonimo.id).where(ParticipanteAnonimo.id == participant_id))
