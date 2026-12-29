from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, update

from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    Partido,
    ParticipanteAnonimo,
    Pronostico,
)


def _admin_headers(context) -> dict[str, str]:
    login = context["client"].post(
        "/api/v1/personal/login",
        json={"rol": "ADMINISTRADOR", "password": "AdminLigaMX2027!"},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_admin_activates_liguilla_phase_and_creates_manual_match(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)

    with context["sessions"].begin() as session:
        session.execute(
            update(FaseTorneo).values(activa=False)
        )

    phase_path = "/api/v1/admin/fases/activa"
    assert context["client"].get(phase_path).status_code == 401
    assert context["client"].get(phase_path, headers=headers).json() is None

    payload = {
        "nombre": "Liguilla Apertura 2026 - Cuartos de Final",
        "tipo_fase": "CUARTOS_FINAL",
    }
    activated = context["client"].post(
        "/api/v1/admin/fases/activar",
        headers=headers,
        json=payload,
    )
    assert activated.status_code == 200
    phase = activated.json()
    assert phase["nombre"] == payload["nombre"]
    assert phase["torneo"] == "Liguilla Apertura 2026"
    assert phase["tipo_fase"] == "CUARTOS_FINAL"
    assert phase["es_promocional"] is True
    assert phase["activa"] is True

    same_phase = context["client"].post(
        "/api/v1/admin/fases/activar",
        headers=headers,
        json=payload,
    )
    assert same_phase.status_code == 200
    assert same_phase.json()["fase_id"] == phase["fase_id"]
    assert context["client"].get(phase_path, headers=headers).json() == same_phase.json()

    created = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "equipo_local_slug": "america",
            "equipo_visitante_slug": "atlas",
            "posicion_local": 1,
            "posicion_visitante": 8,
            "fecha_hora_inicio": (
                context["now"] + timedelta(hours=2)
            ).isoformat(),
            "habilitado_promocion": False,
        },
    )
    assert created.status_code == 201
    assert created.json()["fase_id"] == phase["fase_id"]
    assert created.json()["origen_datos"] == "MANUAL"
    assert created.json()["habilitado_promocion"] is False

    next_match = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "equipo_local_slug": "pachuca",
            "equipo_visitante_slug": "pumas-unam",
            "posicion_local": 4,
            "posicion_visitante": 5,
            "fecha_hora_inicio": (
                context["now"] + timedelta(hours=3)
            ).isoformat(),
            "habilitado_promocion": True,
        },
    )
    assert next_match.status_code == 201
    assert next_match.json()["habilitado_promocion"] is True

    browser_token = str(uuid4())
    bracket_path = "/api/v1/publico/los-peques/liguilla"
    headers_browser = {"X-Browser-Token": browser_token}
    assert context["client"].get(
        bracket_path, headers=headers_browser
    ).status_code == 403
    accepted = context["client"].post(
        "/api/v1/publico/los-peques/aceptar-reglas",
        headers=headers_browser,
    )
    assert accepted.status_code == 201
    bracket = context["client"].get(
        bracket_path, headers=headers_browser
    )
    assert bracket.status_code == 200
    assert bracket.json()["torneo"] == "Liguilla Apertura 2026"
    assert {item["partido_id"] for item in bracket.json()["partidos"]} == {
        created.json()["partido_id"],
        next_match.json()["partido_id"],
    }

    with context["sessions"]() as session:
        assert session.scalar(
            select(func.count()).select_from(FaseTorneo).where(
                FaseTorneo.activa.is_(True)
            )
        ) == 1
        match = session.get(Partido, UUID(created.json()["partido_id"]))
        assert match.fase_id == UUID(phase["fase_id"])


def _create_liguilla(client, headers, name: str) -> dict:
    response = client.post(
        "/api/v1/admin/liguilla/torneos",
        headers=headers,
        json={"nombre": name},
    )
    assert response.status_code == 201
    return response.json()


def _create_manual_for_phase(context, headers, phase_id: str, home: str, away: str, home_position: int, away_position: int, leg: str, hours: int) -> str:
    response = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "fase_id": phase_id,
            "equipo_local_slug": home,
            "equipo_visitante_slug": away,
            "posicion_local": home_position,
            "posicion_visitante": away_position,
            "juego_serie": leg,
            "fecha_hora_inicio": (context["now"] + timedelta(hours=hours)).isoformat(),
        },
    )
    assert response.status_code == 201
    return response.json()["partido_id"]


def test_admin_match_list_and_actions_are_scoped_to_tournament_and_round(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    liguilla_2026 = _create_liguilla(context["client"], headers, "Liguilla MX 2026")
    liguilla_2027 = _create_liguilla(context["client"], headers, "Liguilla MX 2027")
    qf_2026 = next(phase for phase in liguilla_2026["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL")
    sf_2026 = next(phase for phase in liguilla_2026["fases"] if phase["tipo_fase"] == "SEMIFINAL")
    qf_2027 = next(phase for phase in liguilla_2027["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL")

    ida = _create_manual_for_phase(context, headers, qf_2026["fase_id"], "atlas", "club-america", 1, 8, "IDA", 5)
    vuelta = _create_manual_for_phase(context, headers, qf_2026["fase_id"], "club-america", "atlas", 8, 1, "VUELTA", 2)
    next_tie = _create_manual_for_phase(context, headers, qf_2026["fase_id"], "toluca", "pumas-unam", 4, 5, "IDA", 3)
    _create_manual_for_phase(context, headers, sf_2026["fase_id"], "atlas", "toluca", 1, 4, "IDA", 6)
    foreign_match = _create_manual_for_phase(context, headers, qf_2027["fase_id"], "pachuca", "tigres-uanl", 2, 7, "IDA", 7)

    query = f"torneo_id={liguilla_2026['torneo_id']}&tipo_fase=CUARTOS_FINAL"
    listed = context["client"].get(
        f"/api/v1/admin/partidos?{query}", headers=headers
    )
    assert listed.status_code == 200
    assert [item["partido_id"] for item in listed.json()] == [ida, vuelta, next_tie]
    assert foreign_match not in {item["partido_id"] for item in listed.json()}

    mismatch = context["client"].patch(
        f"/api/v1/admin/partidos/{foreign_match}/habilitar?{query}",
        headers=headers,
        json={"habilitado_promocion": True},
    )
    assert mismatch.status_code == 404
    selected = context["client"].patch(
        f"/api/v1/admin/partidos/{ida}/habilitar?{query}",
        headers=headers,
        json={"habilitado_promocion": True},
    )
    assert selected.status_code == 200
    assert selected.json()["partido_id"] == ida


def test_public_history_bracket_and_rewards_only_show_active_tournament(api_context) -> None:
    context = api_context
    admin_headers = _admin_headers(context)
    previous = _create_liguilla(context["client"], admin_headers, "Liguilla MX 2026")
    active = _create_liguilla(context["client"], admin_headers, "Liguilla MX 2027")
    previous_qf = next(phase for phase in previous["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL")
    active_qf = next(phase for phase in active["fases"] if phase["tipo_fase"] == "CUARTOS_FINAL")
    active_sf = next(phase for phase in active["fases"] if phase["tipo_fase"] == "SEMIFINAL")
    active_final = next(phase for phase in active["fases"] if phase["tipo_fase"] == "FINAL")

    activated = context["client"].post(
        f"/api/v1/admin/liguilla/torneos/{active['torneo_id']}/activar-ronda",
        headers=admin_headers,
        json={"nombre": "Cuartos de Final", "tipo_fase": "CUARTOS_FINAL"},
    )
    assert activated.status_code == 200

    with context["sessions"].begin() as session:
        old_match = Partido(
            fase_id=UUID(previous_qf["fase_id"]),
            equipo_local_slug="atlas",
            equipo_visitante_slug="club-america",
            fecha_hora_inicio=context["now"] + timedelta(hours=3),
            goles_local_final=1,
            goles_visitante_final=0,
            estado="CERRADO_ENVIADO",
            habilitado_promocion=True,
        )
        active_match = Partido(
            fase_id=UUID(active_qf["fase_id"]),
            equipo_local_slug="cd-guadalajara",
            equipo_visitante_slug="pachuca",
            fecha_hora_inicio=context["now"] + timedelta(hours=4),
            goles_local_final=2,
            goles_visitante_final=1,
            estado="CERRADO_ENVIADO",
            habilitado_promocion=True,
        )
        semifinal_match = Partido(
            fase_id=UUID(active_sf["fase_id"]),
            equipo_local_slug="monterrey",
            equipo_visitante_slug="cd-guadalajara",
            fecha_hora_inicio=context["now"] + timedelta(hours=5),
            goles_local_final=1,
            goles_visitante_final=0,
            estado="CERRADO_ENVIADO",
            habilitado_promocion=True,
        )
        session.add_all([old_match, active_match, semifinal_match])
        session.flush()
        old_match_id, active_match_id = old_match.id, active_match.id
        semifinal_match_id = semifinal_match.id

    browser_token = str(uuid4())
    accepted = context["client"].post(
        "/api/v1/publico/los-peques/aceptar-reglas",
        headers={"X-Browser-Token": browser_token},
    )
    assert accepted.status_code == 201
    participant_id = UUID(accepted.json()["participante_id"])
    with context["sessions"].begin() as session:
        participant = session.get(ParticipanteAnonimo, participant_id)
        business = session.scalar(select(Negocio).where(Negocio.slug == "los-peques"))
        session.add_all([
            Pronostico(participante_id=participant_id, partido_id=old_match_id, goles_local=1, goles_visitante=0, acertado=True),
            Pronostico(participante_id=participant_id, partido_id=active_match_id, goles_local=2, goles_visitante=1, acertado=True),
            CodigoRecompensa(negocio_id=business.id, fase_id=UUID(previous_qf["fase_id"]), partido_id=old_match_id, participante_id=participant_id, codigo="ABC23", estado="VALIDO", fecha_envio=context["now"], fecha_vencimiento=context["now"] + timedelta(days=7)),
            CodigoRecompensa(negocio_id=business.id, fase_id=UUID(active_qf["fase_id"]), partido_id=active_match_id, participante_id=participant_id, codigo="DEF45", estado="VALIDO", fecha_envio=context["now"], fecha_vencimiento=context["now"] + timedelta(days=7)),
            CodigoRecompensa(negocio_id=business.id, fase_id=UUID(active_sf["fase_id"]), partido_id=semifinal_match_id, participante_id=participant_id, codigo="GHJ67", estado="VALIDO", fecha_envio=context["now"] + timedelta(minutes=1), fecha_vencimiento=context["now"] + timedelta(days=7, minutes=1)),
            CodigoRecompensa(negocio_id=business.id, fase_id=UUID(active_final["fase_id"]), participante_id=participant_id, codigo="KLM89", estado="VALIDO", fecha_envio=context["now"], fecha_vencimiento=context["now"] - timedelta(seconds=1)),
        ])

    browser_headers = {"X-Browser-Token": browser_token}
    history = context["client"].get(
        "/api/v1/publico/los-peques/historial", headers=browser_headers
    )
    assert history.status_code == 200
    assert [item["partido_id"] for item in history.json()["pronosticos"]] == [str(active_match_id)]

    bracket = context["client"].get(
        "/api/v1/publico/los-peques/liguilla", headers=browser_headers
    )
    assert bracket.status_code == 200
    assert bracket.json()["torneo"] == "Liguilla MX 2027"
    assert {
        item["partido_id"] for item in bracket.json()["partidos"]
    } == {str(active_match_id), str(semifinal_match_id)}

    rewards = context["client"].get(
        "/api/v1/publico/los-peques/recompensas", headers=browser_headers
    )
    assert rewards.status_code == 200
    assert rewards.json()["codigo"] == "GHJ67"
    current_rewards = rewards.json()["recompensas"]
    assert {item["codigo"] for item in current_rewards} == {"DEF45", "GHJ67"}
    assert {item["ronda"] for item in current_rewards} == {
        "Cuartos de Final",
        "Semifinal",
    }
    quarter_reward = next(item for item in current_rewards if item["codigo"] == "DEF45")
    assert quarter_reward["partido"] == "Chivas Guadalajara vs Pachuca"
    semifinal_reward = next(item for item in current_rewards if item["codigo"] == "GHJ67")
    assert semifinal_reward["partido"] == "Monterrey vs Chivas Guadalajara"


def test_admin_deletes_finished_match_and_preserves_issued_rewards(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    created = context["client"].post(
        "/api/v1/admin/partidos/manual",
        headers=headers,
        json={
            "equipo_local_slug": "club-america",
            "equipo_visitante_slug": "atlas",
            "fecha_hora_inicio": (
                context["now"] + timedelta(hours=2)
            ).isoformat(),
        },
    )
    assert created.status_code == 201
    match_id = UUID(created.json()["partido_id"])

    with context["sessions"].begin() as session:
        business = session.scalar(
            select(Negocio).where(Negocio.slug == "los-peques")
        )
        participant = ParticipanteAnonimo(
            negocio_id=business.id,
            browser_token=uuid4(),
            acepto_reglas=True,
        )
        session.add(participant)
        session.flush()
        session.add(
            CodigoRecompensa(
                negocio_id=business.id,
                fase_id=UUID(created.json()["fase_id"]),
                partido_id=match_id,
                participante_id=participant.id,
                codigo="ABC23",
                estado="VALIDO",
                fecha_envio=context["now"],
                fecha_vencimiento=context["now"] + timedelta(days=7),
            )
        )

    finished = context["client"].put(
        f"/api/v1/admin/partidos/{match_id}/resultado",
        headers=headers,
        json={
            "estado": "FINALIZADO_RETENIDO",
            "goles_local_final": 1,
            "goles_visitante_final": 0,
        },
    )
    assert finished.status_code == 200

    deleted = context["client"].delete(
        f"/api/v1/admin/partidos/{match_id}",
        headers=headers,
    )
    assert deleted.status_code == 200
    assert deleted.json() == {
        "partido_id": str(match_id),
        "eliminado": True,
        "codigos_preservados": 1,
    }
    with context["sessions"]() as session:
        assert session.get(Partido, match_id) is None
        reward = session.scalar(
            select(CodigoRecompensa).where(CodigoRecompensa.codigo == "ABC23")
        )
        assert reward is not None
        assert reward.partido_id is None
        assert reward.estado == "VALIDO"


def test_admin_deletes_all_inactive_phases_and_matches_in_tournament(api_context) -> None:
    context = api_context
    headers = _admin_headers(context)
    with context["sessions"].begin() as session:
        quarterfinals = FaseTorneo(
            nombre="Liguilla MX 2025 - Cuartos de Final",
            torneo="Liguilla MX 2025",
            orden=1,
            activa=False,
            tipo_fase="CUARTOS_FINAL",
            es_promocional=True,
        )
        semifinals = FaseTorneo(
            nombre="Liguilla MX 2025 - Semifinal",
            torneo="Liguilla MX 2025",
            orden=2,
            activa=False,
            tipo_fase="SEMIFINAL",
            es_promocional=True,
        )
        session.add_all((quarterfinals, semifinals))
        session.flush()
        match = Partido(
            fase_id=quarterfinals.id,
            equipo_local_slug="atlas",
            equipo_visitante_slug="club-america",
            fecha_hora_inicio=context["now"] + timedelta(days=3),
        )
        session.add(match)
        session.flush()
        business = session.scalar(
            select(Negocio).where(Negocio.slug == "los-peques")
        )
        participant = ParticipanteAnonimo(
            negocio_id=business.id,
            browser_token=uuid4(),
            acepto_reglas=True,
        )
        session.add(participant)
        session.flush()
        session.add(
            Pronostico(
                participante_id=participant.id,
                partido_id=match.id,
                goles_local=1,
                goles_visitante=0,
            )
        )
        session.add(
            CodigoRecompensa(
                negocio_id=business.id,
                fase_id=quarterfinals.id,
                participante_id=participant.id,
                codigo="BCD23",
                estado="VALIDO",
            )
        )
        phase_id = quarterfinals.id

    phases = context["client"].get(
        "/api/v1/admin/liguilla/fases", headers=headers
    )
    assert phases.status_code == 200
    tournament_phases = [
        item
        for item in phases.json()
        if item["torneo"] == "Liguilla MX 2025"
    ]
    assert len(tournament_phases) == 2
    assert context["client"].delete(
        f"/api/v1/admin/liguilla/fases/{context['phase_id']}",
        headers=headers,
    ).status_code == 409

    deleted = context["client"].delete(
        f"/api/v1/admin/liguilla/fases/{phase_id}",
        headers=headers,
    )
    assert deleted.status_code == 200
    assert deleted.json()["torneo"] == "Liguilla MX 2025"
    assert deleted.json()["fases_eliminadas"] == 2
    assert deleted.json()["partidos_eliminados"] == 1
    with context["sessions"]() as session:
        assert session.scalar(
            select(func.count()).select_from(FaseTorneo).where(
                FaseTorneo.torneo == "Liguilla MX 2025"
            )
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(Partido).where(
                Partido.fase_id == phase_id
            )
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(Pronostico)
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(CodigoRecompensa).where(
                CodigoRecompensa.codigo == "BCD23"
            )
        ) == 0


def _activate_round(context, headers, tournament: dict, round_type: str, name: str) -> None:
    response = context["client"].post(
        f"/api/v1/admin/liguilla/torneos/{tournament['torneo_id']}/activar-ronda",
        headers=headers,
        json={"nombre": name, "tipo_fase": round_type},
    )
    assert response.status_code == 200


def test_rewards_keep_one_card_per_round_and_only_reveal_current_codes(api_context) -> None:
    context = api_context
    admin_headers = _admin_headers(context)
    tournament = _create_liguilla(context["client"], admin_headers, "Liguilla MX 2028")
    phases = {phase["tipo_fase"]: UUID(phase["fase_id"]) for phase in tournament["fases"]}
    _activate_round(context, admin_headers, tournament, "SEMIFINAL", "Semifinal")

    browser_token = str(uuid4())
    accepted = context["client"].post(
        "/api/v1/publico/los-peques/aceptar-reglas",
        headers={"X-Browser-Token": browser_token},
    )
    participant_id = UUID(accepted.json()["participante_id"])
    with context["sessions"].begin() as session:
        business = session.scalar(select(Negocio).where(Negocio.slug == "los-peques"))
        quarter = Partido(fase_id=phases["CUARTOS_FINAL"], equipo_local_slug="cd-guadalajara", equipo_visitante_slug="pachuca", juego_serie="IDA", fecha_hora_inicio=context["now"] - timedelta(days=3), goles_local_final=1, goles_visitante_final=2, estado="CERRADO_ENVIADO")
        semifinal = Partido(fase_id=phases["SEMIFINAL"], equipo_local_slug="monterrey", equipo_visitante_slug="cd-guadalajara", juego_serie="IDA", fecha_hora_inicio=context["now"] - timedelta(hours=3), goles_local_final=0, goles_visitante_final=0, estado="FINALIZADO_RETENIDO")
        session.add_all([quarter, semifinal])
        session.flush()
        session.add_all([
            CodigoRecompensa(negocio_id=business.id, fase_id=phases["CUARTOS_FINAL"], partido_id=quarter.id, participante_id=participant_id, codigo="RCL23", estado="RECLAMADO", fecha_envio=context["now"] - timedelta(days=2), fecha_vencimiento=context["now"] + timedelta(days=5), fecha_canje=context["now"] - timedelta(days=1)),
            CodigoRecompensa(negocio_id=business.id, fase_id=phases["SEMIFINAL"], partido_id=semifinal.id, participante_id=participant_id, codigo="RTN45", estado="RETENIDO"),
        ])

    headers = {"X-Browser-Token": browser_token}
    payload = context["client"].get("/api/v1/publico/los-peques/recompensas", headers=headers).json()
    rounds = payload["rondas"]
    assert [item["tipo_fase"] for item in rounds] == ["CUARTOS_FINAL", "SEMIFINAL"]
    quarter_round, semifinal_round = rounds
    assert quarter_round["estado_codigo"] == "RECLAMADO"
    assert quarter_round["codigo"] is None
    assert quarter_round["partido"] == "Chivas Guadalajara vs Pachuca"
    assert quarter_round["fecha_reclamo"] is not None
    assert semifinal_round["estado_codigo"] == "RETENIDO"
    assert semifinal_round["codigo"] is None
    assert semifinal_round["equipo_local_slug"] == "monterrey"
    assert "RCL23" not in str(payload["recompensas"]) and "RTN45" not in str(payload)

    # Al liberar Semifinal, ambas rondas conviven: la nueva no sustituye a la previa.
    with context["sessions"].begin() as session:
        session.execute(
            update(CodigoRecompensa)
            .where(CodigoRecompensa.codigo == "RTN45")
            .values(estado="VALIDO", fecha_envio=context["now"], fecha_vencimiento=context["now"] + timedelta(days=7))
        )
    rounds = context["client"].get("/api/v1/publico/los-peques/recompensas", headers=headers).json()["rondas"]
    assert [(item["tipo_fase"], item["estado_codigo"], item["codigo"]) for item in rounds] == [
        ("CUARTOS_FINAL", "RECLAMADO", None),
        ("SEMIFINAL", "VALIDO", "RTN45"),
    ]

    # Pasados los 7 días el código deja de revelarse aunque el job aún no corra.
    with context["sessions"].begin() as session:
        session.execute(
            update(CodigoRecompensa)
            .where(CodigoRecompensa.codigo == "RTN45")
            .values(fecha_vencimiento=context["now"] - timedelta(seconds=1))
        )
    rounds = context["client"].get("/api/v1/publico/los-peques/recompensas", headers=headers).json()["rondas"]
    assert rounds[1]["estado_codigo"] == "VENCIDO"
    assert rounds[1]["codigo"] is None


def test_bracket_uses_official_seed_order_tiebreak_and_champion(api_context) -> None:
    context = api_context
    admin_headers = _admin_headers(context)
    tournament = _create_liguilla(context["client"], admin_headers, "Liguilla MX 2029")
    phases = {phase["tipo_fase"]: UUID(phase["fase_id"]) for phase in tournament["fases"]}
    _activate_round(context, admin_headers, tournament, "FINAL", "Final")

    def series(phase: str, home: str, away: str, home_pos: int, away_pos: int, ida: tuple[int, int], vuelta: tuple[int, int], day: int) -> list[Partido]:
        return [
            Partido(fase_id=phases[phase], equipo_local_slug=home, equipo_visitante_slug=away, posicion_local=home_pos, posicion_visitante=away_pos, juego_serie="IDA", fecha_hora_inicio=context["now"] - timedelta(days=day), goles_local_final=ida[0], goles_visitante_final=ida[1], estado="CERRADO_ENVIADO"),
            Partido(fase_id=phases[phase], equipo_local_slug=away, equipo_visitante_slug=home, posicion_local=away_pos, posicion_visitante=home_pos, juego_serie="VUELTA", fecha_hora_inicio=context["now"] - timedelta(days=day - 1), goles_local_final=vuelta[0], goles_visitante_final=vuelta[1], estado="CERRADO_ENVIADO"),
        ]

    with context["sessions"].begin() as session:
        # Se insertan desordenadas a propósito; 4° vs 5° empata 4-4 en el global.
        session.add_all([
            *series("CUARTOS_FINAL", "atlas", "toluca", 4, 5, (2, 2), (2, 2), 20),
            *series("CUARTOS_FINAL", "club-america", "monterrey", 3, 6, (0, 0), (2, 0), 19),
            *series("CUARTOS_FINAL", "cruz-azul", "club-leon", 2, 7, (4, 0), (2, 2), 18),
            *series("CUARTOS_FINAL", "cd-guadalajara", "pachuca", 1, 8, (1, 2), (1, 4), 17),
            *series("SEMIFINAL", "cruz-azul", "atlas", 2, 3, (1, 1), (0, 0), 10),
            *series("SEMIFINAL", "cd-guadalajara", "monterrey", 1, 4, (0, 0), (2, 1), 9),
            *series("FINAL", "cruz-azul", "monterrey", 2, 4, (1, 0), (1, 1), 4),
        ])

    browser_token = str(uuid4())
    context["client"].post("/api/v1/publico/los-peques/aceptar-reglas", headers={"X-Browser-Token": browser_token})
    bracket = context["client"].get("/api/v1/publico/los-peques/liguilla", headers={"X-Browser-Token": browser_token}).json()

    ties = bracket["enfrentamientos"]
    seeds = [(item["tipo_fase"], sorted((item["posicion_equipo_a"], item["posicion_equipo_b"]))) for item in ties]
    assert seeds == [
        ("CUARTOS_FINAL", [1, 8]),
        ("CUARTOS_FINAL", [2, 7]),
        ("CUARTOS_FINAL", [3, 6]),
        ("CUARTOS_FINAL", [4, 5]),
        ("SEMIFINAL", [1, 4]),
        ("SEMIFINAL", [2, 3]),
        ("FINAL", [2, 4]),
    ]
    winners = [item["clasificado_slug"] for item in ties]
    # Chivas gana 5-3; Cruz Azul 6-2; Monterrey 2-0; Atlas avanza por mejor posición (4-4).
    assert winners[:4] == ["cd-guadalajara", "cruz-azul", "monterrey", "atlas"]
    # Semifinal 2° vs 3° empata 1-1: avanza Cruz Azul por posición.
    assert winners[4:6] == ["monterrey", "cruz-azul"]
    assert winners[6] == "cruz-azul"
    assert bracket["campeon_slug"] == "cruz-azul"


def test_bracket_final_tie_or_pending_leg_has_no_champion(api_context) -> None:
    context = api_context
    admin_headers = _admin_headers(context)
    tournament = _create_liguilla(context["client"], admin_headers, "Liguilla MX 2030")
    final_id = next(UUID(phase["fase_id"]) for phase in tournament["fases"] if phase["tipo_fase"] == "FINAL")
    _activate_round(context, admin_headers, tournament, "FINAL", "Final")
    with context["sessions"].begin() as session:
        session.add_all([
            Partido(fase_id=final_id, equipo_local_slug="toluca", equipo_visitante_slug="tigres-uanl", posicion_local=1, posicion_visitante=2, juego_serie="IDA", fecha_hora_inicio=context["now"] - timedelta(days=2), goles_local_final=1, goles_visitante_final=1, estado="CERRADO_ENVIADO"),
            Partido(fase_id=final_id, equipo_local_slug="tigres-uanl", equipo_visitante_slug="toluca", posicion_local=2, posicion_visitante=1, juego_serie="VUELTA", fecha_hora_inicio=context["now"] + timedelta(days=1)),
        ])
    token = str(uuid4())
    context["client"].post("/api/v1/publico/los-peques/aceptar-reglas", headers={"X-Browser-Token": token})
    headers = {"X-Browser-Token": token}
    pending = context["client"].get("/api/v1/publico/los-peques/liguilla", headers=headers).json()
    assert pending["enfrentamientos"][0]["clasificado_slug"] is None
    assert pending["campeon_slug"] is None

    with context["sessions"].begin() as session:
        session.execute(
            update(Partido)
            .where(Partido.fase_id == final_id, Partido.juego_serie == "VUELTA")
            .values(goles_local_final=0, goles_visitante_final=0, estado="CERRADO_ENVIADO")
        )
    tied = context["client"].get("/api/v1/publico/los-peques/liguilla", headers=headers).json()
    # En la Final el empate global no se desempata por posición (tiempo extra/penales).
    assert tied["campeon_slug"] is None
