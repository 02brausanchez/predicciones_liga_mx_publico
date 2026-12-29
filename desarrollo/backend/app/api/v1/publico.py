from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
)
from app.schemas.admin import SuscripcionPushRequest
from app.schemas.publico import (
    AceptarReglasResponse,
    AciertoRetenidoResponse,
    BracketLiguillaResponse,
    EstadoNegocioResponse,
    GuardarPronosticoResponse,
    HistorialItemResponse,
    HistorialResponse,
    MarcadorPronostico,
    OcultarHistorialResponse,
    PartidoBracketResponse,
    EnfrentamientoLiguillaResponse,
    MarcadorGlobalResponse,
    PartidoResponse,
    PronosticoPartidoResponse,
    RecompensaPublicaResponse,
    RecompensaRondaResponse,
    RecompensasResponse,
)
from app.services.participacion_srv import (
    get_business,
    get_active_liguilla_phase,
    get_participant,
    hide_resolved_history,
    is_business_open,
    save_prediction,
    validate_browser_token,
)
from app.services.modo_controlado_srv import (
    SERIES_PER_ROUND,
    is_controlled_match,
    round_of,
)
from app.services.partidos_srv import is_liguilla_phase, series_outcome
from app.services.push_srv import club_name, save_subscription
from app.core.timezone import as_mexico_city, now_mexico_city


router = APIRouter(prefix="/publico/{negocio_slug}", tags=["publico"])


def _browser_token(
    x_browser_token: UUID = Header(..., alias="X-Browser-Token"),
) -> UUID:
    try:
        return validate_browser_token(x_browser_token)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error


def _optional_browser_token(
    x_browser_token: UUID | None = Header(None, alias="X-Browser-Token"),
) -> UUID | None:
    if x_browser_token is None:
        return None
    return _browser_token(x_browser_token)


def _active_tournament_phases(session: Session) -> tuple[FaseTorneo | None, list[FaseTorneo]]:
    active_phase = get_active_liguilla_phase(session)
    if active_phase is None or active_phase.torneo.strip().casefold() in {
        "cuartos de final",
        "semifinal",
        "final",
    }:
        return None, []
    phases = [
        phase
        for phase in session.scalars(
            select(FaseTorneo)
            .where(FaseTorneo.torneo == active_phase.torneo)
            .order_by(FaseTorneo.orden, FaseTorneo.nombre)
        )
        if is_liguilla_phase(phase)
    ]
    return active_phase, phases


@router.get("/estado", response_model=EstadoNegocioResponse)
def estado_negocio(
    negocio_slug: str,
    browser_token: UUID | None = Depends(_optional_browser_token),
    session: Session = Depends(get_db),
) -> EstadoNegocioResponse:
    business = get_business(session, negocio_slug)
    participant = (
        get_participant(
            session,
            business.id,
            browser_token,
            required=False,
        )
        if browser_token is not None
        else None
    )
    return EstadoNegocioResponse(
        negocio_slug=business.slug,
        nombre=business.nombre,
        logo_filename=business.logo_filename,
        hora_inicio_participacion=business.hora_inicio_participacion,
        hora_fin_participacion=business.hora_fin_participacion,
        compra_minima=business.compra_minima,
        descripcion_premio=business.descripcion_premio,
        habilitado_manual=business.habilitado_manual,
        abierto=is_business_open(business),
        acepto_reglas=bool(participant and participant.acepto_reglas),
    )


@router.post(
    "/aceptar-reglas",
    response_model=AceptarReglasResponse,
    status_code=status.HTTP_201_CREATED,
)
def aceptar_reglas(
    negocio_slug: str,
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> AceptarReglasResponse:
    business = get_business(session, negocio_slug)
    participant = get_participant(
        session, business.id, browser_token, required=False
    )
    if participant is None:
        participant = ParticipanteAnonimo(
            negocio_id=business.id,
            browser_token=browser_token,
            acepto_reglas=True,
        )
        session.add(participant)
    else:
        participant.acepto_reglas = True
    session.commit()
    session.refresh(participant)
    return AceptarReglasResponse(
        participante_id=participant.id,
        acepto_reglas=participant.acepto_reglas,
    )


@router.get("/partidos", response_model=list[PartidoResponse])
def listar_partidos(
    negocio_slug: str,
    juego_serie: str | None = Query(default=None, pattern="^(IDA|VUELTA)$"),
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> list[PartidoResponse]:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    active_phase = get_active_liguilla_phase(session)
    if active_phase is None:
        return []
    matches = session.scalars(
        select(Partido)
        .where(
            Partido.fase_id == active_phase.id,
            *([Partido.juego_serie == juego_serie] if juego_serie else []),
        )
        .order_by(Partido.fecha_hora_inicio)
    ).all()
    predictions = session.scalars(
        select(Pronostico).where(
            Pronostico.participante_id == participant.id,
            Pronostico.partido_id.in_([match.id for match in matches]),
        )
    ).all()
    predictions_by_match = {prediction.partido_id: prediction for prediction in predictions}
    now = now_mexico_city()
    results: list[PartidoResponse] = []
    for match in matches:
        kickoff = as_mexico_city(match.fecha_hora_inicio)
        close_at = kickoff - timedelta(minutes=30)
        remaining = max(0, int((close_at - now).total_seconds()))
        prediction = predictions_by_match.get(match.id)
        results.append(
            PartidoResponse(
                partido_id=match.id,
                fase_id=match.fase_id,
                tipo_fase=active_phase.tipo_fase,
                fase_nombre=active_phase.nombre,
                juego_serie=match.juego_serie,
                equipo_local_slug=match.equipo_local_slug,
                equipo_visitante_slug=match.equipo_visitante_slug,
                posicion_local=match.posicion_local,
                posicion_visitante=match.posicion_visitante,
                fecha_hora_inicio=kickoff,
                fecha_cierre_pronosticos=close_at,
                segundos_para_cierre=remaining,
                estado=match.estado,
                habilitado_promocion=match.habilitado_promocion,
                pronostico_actual=(
                    PronosticoPartidoResponse(
                        pronostico_id=prediction.id,
                        goles_local=prediction.goles_local,
                        goles_visitante=prediction.goles_visitante,
                    )
                    if prediction
                    else None
                ),
            )
        )
    return results


@router.get("/liguilla", response_model=BracketLiguillaResponse)
def consultar_bracket_liguilla(
    negocio_slug: str,
    juego_serie: str | None = Query(default=None, pattern="^(IDA|VUELTA)$"),
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> BracketLiguillaResponse:
    business = get_business(session, negocio_slug)
    get_participant(session, business.id, browser_token)

    active_phase, phases = _active_tournament_phases(session)
    if active_phase is None:
        return BracketLiguillaResponse(torneo=None, partidos=[])
    phase_by_id = {phase.id: phase for phase in phases}
    matches = session.scalars(
        select(Partido)
        .where(Partido.fase_id.in_(phase_by_id))
        .order_by(Partido.fecha_hora_inicio, Partido.id)
    ).all()
    bracket_matches = [
        PartidoBracketResponse(
            partido_id=match.id,
            fase_id=match.fase_id,
            fase_nombre=phase_by_id[match.fase_id].nombre,
            tipo_fase=phase_by_id[match.fase_id].tipo_fase,
            orden_fase=phase_by_id[match.fase_id].orden,
            juego_serie=match.juego_serie,
            equipo_local_slug=match.equipo_local_slug,
            equipo_visitante_slug=match.equipo_visitante_slug,
            posicion_local=match.posicion_local,
            posicion_visitante=match.posicion_visitante,
            fecha_hora_inicio=match.fecha_hora_inicio,
            goles_local_final=match.goles_local_final,
            goles_visitante_final=match.goles_visitante_final,
            estado=match.estado,
            tiempo_extra=match.tiempo_extra,
            goles_local_tiempo_extra=match.goles_local_tiempo_extra,
            goles_visitante_tiempo_extra=match.goles_visitante_tiempo_extra,
            penales_local=match.penales_local,
            penales_visitante=match.penales_visitante,
        )
        for match in matches
    ]
    grouped: dict[tuple[UUID, str, str], list[PartidoBracketResponse]] = {}
    for item in bracket_matches:
        teams = tuple(sorted((item.equipo_local_slug, item.equipo_visitante_slug)))
        grouped.setdefault((item.fase_id, teams[0], teams[1]), []).append(item)
    enfrentamientos = []
    for (phase_id, team_a, team_b), legs in grouped.items():
        ida = next((item for item in legs if item.juego_serie == "IDA"), None)
        vuelta = next((item for item in legs if item.juego_serie == "VUELTA"), None)
        phase = phase_by_id[phase_id]
        position_a = _team_position((ida, vuelta), team_a)
        position_b = _team_position((ida, vuelta), team_b)
        outcome = series_outcome(
            phase.tipo_fase, (ida, vuelta), (team_a, position_a), (team_b, position_b)
        )
        enfrentamientos.append(EnfrentamientoLiguillaResponse(
            fase_id=phase_id,
            tipo_fase=phase.tipo_fase,
            fase_nombre=phase.nombre,
            orden_fase=phase.orden,
            equipo_a_slug=team_a,
            equipo_b_slug=team_b,
            ida=ida,
            vuelta=vuelta,
            marcador_global=MarcadorGlobalResponse(
                equipo_a_slug=team_a,
                equipo_b_slug=team_b,
                goles_equipo_a=outcome.global_goals[team_a] if outcome.has_result else None,
                goles_equipo_b=outcome.global_goals[team_b] if outcome.has_result else None,
            ),
            posicion_equipo_a=position_a,
            posicion_equipo_b=position_b,
            clasificado_slug=outcome.winner,
            penales_equipo_a=outcome.penalties[team_a] if outcome.penalties else None,
            penales_equipo_b=outcome.penalties[team_b] if outcome.penalties else None,
            definido_por=outcome.decided_by,
        ))
    enfrentamientos.sort(key=_official_tie_order)
    enfrentamientos = _cap_series(
        enfrentamientos,
        {phase_id: round_of(phase) for phase_id, phase in phase_by_id.items()},
        {match.id for match in matches if is_controlled_match(match)},
    )
    shown_ids = {
        leg.partido_id
        for tie in enfrentamientos
        for leg in (tie.ida, tie.vuelta)
        if leg is not None
    }
    final_tie = next(
        (tie for tie in enfrentamientos if tie.tipo_fase == "FINAL"), None
    )
    return BracketLiguillaResponse(
        torneo=active_phase.torneo,
        partidos=[
            item
            for item in bracket_matches
            if item.partido_id in shown_ids
            and (juego_serie is None or item.juego_serie == juego_serie)
        ],
        enfrentamientos=enfrentamientos,
        campeon_slug=final_tie.clasificado_slug if final_tie else None,
    )


def _cap_series(
    ties: list[EnfrentamientoLiguillaResponse],
    round_by_phase: dict[UUID, str | None],
    controlled_ids: set[UUID],
) -> list[EnfrentamientoLiguillaResponse]:
    """Nunca más de 4 series en Cuartos, 2 en Semifinal y 1 en Final.

    Si una Liguilla heredada mezcla partidos simulados con manuales o reales,
    prevalecen los no simulados y, después, el orden oficial de la llave.
    """

    def simulated(tie: EnfrentamientoLiguillaResponse) -> bool:
        legs = [leg for leg in (tie.ida, tie.vuelta) if leg is not None]
        return bool(legs) and all(leg.partido_id in controlled_ids for leg in legs)

    kept: list[EnfrentamientoLiguillaResponse] = []
    by_round: dict[str | None, list[EnfrentamientoLiguillaResponse]] = {}
    for tie in ties:
        by_round.setdefault(round_by_phase.get(tie.fase_id), []).append(tie)
    for kind, items in by_round.items():
        capacity = SERIES_PER_ROUND.get(kind or "")
        if capacity is not None and len(items) > capacity:
            items = sorted(
                items, key=lambda tie: (simulated(tie), _official_tie_order(tie))
            )[:capacity]
        kept.extend(items)
    kept.sort(key=_official_tie_order)
    return kept


def _team_position(
    legs: tuple[PartidoBracketResponse | None, ...], slug: str
) -> int | None:
    """Mejor posición en la tabla registrada para el club en la serie."""
    positions = [
        leg.posicion_local if leg.equipo_local_slug == slug else leg.posicion_visitante
        for leg in legs
        if leg is not None
    ]
    known = [position for position in positions if position is not None]
    return min(known) if known else None


def _official_tie_order(tie: EnfrentamientoLiguillaResponse) -> tuple:
    """Orden oficial de la llave: el mejor sembrado de cada serie primero.

    Cuartos: 1° vs 8°, 2° vs 7°, 3° vs 6°, 4° vs 5°. Semifinal: 1° vs 4°,
    2° vs 3°. Las posiciones desconocidas van al final.
    """
    unknown = 99
    seeds = sorted(
        position if position is not None else unknown
        for position in (tie.posicion_equipo_a, tie.posicion_equipo_b)
    )
    return (tie.orden_fase, seeds[0], seeds[1], tie.equipo_a_slug)


@router.put(
    "/pronosticos/{partido_id}",
    response_model=GuardarPronosticoResponse,
)
def guardar_pronostico(
    negocio_slug: str,
    partido_id: UUID,
    payload: MarcadorPronostico,
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> GuardarPronosticoResponse:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    match = session.get(Partido, partido_id)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Partido no encontrado.",
        )
    prediction = save_prediction(
        session,
        business,
        participant,
        match,
        payload.goles_local,
        payload.goles_visitante,
    )
    return GuardarPronosticoResponse(
        pronostico_id=prediction.id,
        partido_id=prediction.partido_id,
        goles_local=prediction.goles_local,
        goles_visitante=prediction.goles_visitante,
        actualizado_en=prediction.actualizado_en,
    )


@router.get("/historial", response_model=HistorialResponse)
def listar_historial(
    negocio_slug: str,
    ronda: str | None = Query(default=None, pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$"),
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> HistorialResponse:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    active_phase, phases = _active_tournament_phases(session)
    if active_phase is None:
        return HistorialResponse(pronosticos=[])
    phase_ids = [phase.id for phase in phases]
    if not phase_ids:
        return HistorialResponse(pronosticos=[])
    rows = session.execute(
        select(Pronostico, Partido, FaseTorneo)
        .join(Partido, Partido.id == Pronostico.partido_id)
        .join(FaseTorneo, FaseTorneo.id == Partido.fase_id)
        .where(
            Pronostico.participante_id == participant.id,
            Pronostico.visible_en_historial.is_(True),
            FaseTorneo.id.in_(phase_ids),
            *([FaseTorneo.tipo_fase == ronda] if ronda else []),
        )
        .order_by(Partido.fecha_hora_inicio.asc(), Partido.id.asc())
    ).all()
    return HistorialResponse(
        pronosticos=[
            HistorialItemResponse(
                pronostico_id=prediction.id,
                partido_id=match.id,
                tipo_fase=phase.tipo_fase,
                fase_nombre=phase.nombre,
                juego_serie=match.juego_serie,
                equipo_local_slug=match.equipo_local_slug,
                equipo_visitante_slug=match.equipo_visitante_slug,
                goles_local=prediction.goles_local,
                goles_visitante=prediction.goles_visitante,
                goles_local_final=match.goles_local_final,
                goles_visitante_final=match.goles_visitante_final,
                acertado=prediction.acertado,
                estado_partido=match.estado,
                fecha_hora_inicio=match.fecha_hora_inicio,
            )
            for prediction, match, phase in rows
            if is_liguilla_phase(phase)
        ]
    )


@router.delete("/historial", response_model=OcultarHistorialResponse)
def limpiar_historial(
    negocio_slug: str,
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> OcultarHistorialResponse:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    active_phase, phases = _active_tournament_phases(session)
    if active_phase is None:
        return OcultarHistorialResponse(pronosticos_ocultos=0)
    hidden = hide_resolved_history(
        session, participant.id, phase_ids=[phase.id for phase in phases]
    )
    return OcultarHistorialResponse(pronosticos_ocultos=hidden)


@router.post("/push/suscribir", status_code=status.HTTP_201_CREATED)
def suscribir_push(
    negocio_slug: str,
    payload: SuscripcionPushRequest,
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    save_subscription(
        session,
        participant,
        payload.endpoint,
        payload.keys["p256dh"],
        payload.keys["auth"],
    )
    return {"suscrito": True}


@router.get("/recompensas", response_model=RecompensasResponse)
def consultar_recompensas(
    negocio_slug: str,
    browser_token: UUID = Depends(_browser_token),
    session: Session = Depends(get_db),
) -> RecompensasResponse:
    business = get_business(session, negocio_slug)
    participant = get_participant(session, business.id, browser_token)
    assert participant is not None
    active_phase, phases = _active_tournament_phases(session)
    phase_ids = [item.id for item in phases]
    rewards = session.scalars(
        select(CodigoRecompensa).where(
            CodigoRecompensa.negocio_id == business.id,
            CodigoRecompensa.participante_id == participant.id,
            CodigoRecompensa.fase_id.in_(phase_ids) if phase_ids else False,
            CodigoRecompensa.estado == "VALIDO",
            CodigoRecompensa.fecha_vencimiento > now_mexico_city(),
        ).order_by(CodigoRecompensa.fecha_envio.asc())
    ).all()
    retained: AciertoRetenidoResponse | None = None
    if active_phase is not None:
        hit = session.execute(
            select(Partido, FaseTorneo)
            .join(FaseTorneo, FaseTorneo.id == Partido.fase_id)
            .join(CodigoRecompensa, CodigoRecompensa.partido_id == Partido.id)
            .where(CodigoRecompensa.participante_id == participant.id,
                   CodigoRecompensa.negocio_id == business.id,
                   CodigoRecompensa.estado == "RETENIDO",
                   FaseTorneo.torneo == active_phase.torneo)
            .order_by(CodigoRecompensa.id.desc()).limit(1)
        ).first()
        if hit:
            match, phase = hit
            retained = AciertoRetenidoResponse(
                equipo_local_slug=match.equipo_local_slug,
                equipo_visitante_slug=match.equipo_visitante_slug,
                ronda=phase.nombre,
                partido_id=match.id,
            )
    # El campo legado `codigo` conserva el comportamiento previo aunque el
    # código no tenga fecha de vencimiento (registros históricos/importados).
    reward = rewards[-1] if rewards else None
    if reward is None and active_phase is not None:
        reward = session.scalar(
            select(CodigoRecompensa)
            .where(CodigoRecompensa.negocio_id == business.id,
                   CodigoRecompensa.participante_id == participant.id,
                   CodigoRecompensa.fase_id.in_(phase_ids),
                   CodigoRecompensa.estado != "RETENIDO")
            .order_by(CodigoRecompensa.fecha_envio.desc())
        )
    return RecompensasResponse(
        negocio_slug=business.slug,
        compra_minima=business.compra_minima,
        descripcion_premio=business.descripcion_premio,
        codigo=reward.codigo if reward else None,
        estado_codigo=reward.estado if reward else None,
        fecha_vencimiento=reward.fecha_vencimiento if reward else None,
        recompensas=[
            RecompensaPublicaResponse(
                codigo=item.codigo,
                estado_codigo=item.estado,
                fecha_vencimiento=item.fecha_vencimiento,
                partido_id=item.partido_id,
                fase_id=item.fase_id,
                tipo_fase=phase.tipo_fase,
                ronda=phase.nombre,
                fecha=match.fecha_hora_inicio if match else None,
                equipo_local_slug=match.equipo_local_slug if match else None,
                equipo_visitante_slug=match.equipo_visitante_slug if match else None,
                partido=(
                    f"{club_name(match.equipo_local_slug)} vs "
                    f"{club_name(match.equipo_visitante_slug)}"
                    if match
                    else "Partido de Liguilla"
                ),
            )
            for item, phase, match in session.execute(
                select(CodigoRecompensa, FaseTorneo, Partido)
                .join(FaseTorneo, FaseTorneo.id == CodigoRecompensa.fase_id)
                .outerjoin(Partido, Partido.id == CodigoRecompensa.partido_id)
                .where(
                    CodigoRecompensa.id.in_([item.id for item in rewards])
                )
                .order_by(CodigoRecompensa.fecha_envio.asc())
            ).all()
        ],
        acierto_retenido=retained,
        rondas=_reward_rounds(session, business, participant, phases),
    )


def _reward_rounds(
    session: Session,
    business: Negocio,
    participant: ParticipanteAnonimo,
    phases: list[FaseTorneo],
) -> list[RecompensaRondaResponse]:
    """Una tarjeta por (ronda, juego de serie) del torneo activo (RN-13).

    Cada participante puede tener un código en la Ida y otro en la Vuelta de
    cada ronda; cada uno se devuelve por separado para que ninguno sustituya
    ni oculte a otro. El texto del código solo viaja cuando está
    vigente: los retenidos aún no se liberan (RN-11) y los reclamados o
    vencidos ya no son canjeables (RN-15, RN-17).
    """
    if not phases:
        return []
    now = now_mexico_city()
    rows = session.execute(
        select(CodigoRecompensa, FaseTorneo, Partido)
        .join(FaseTorneo, FaseTorneo.id == CodigoRecompensa.fase_id)
        .outerjoin(Partido, Partido.id == CodigoRecompensa.partido_id)
        .where(
            CodigoRecompensa.negocio_id == business.id,
            CodigoRecompensa.participante_id == participant.id,
            CodigoRecompensa.fase_id.in_([phase.id for phase in phases]),
        )
        .order_by(
            FaseTorneo.orden,
            FaseTorneo.nombre,
            CodigoRecompensa.juego_serie,
        )
    ).all()
    rounds: list[RecompensaRondaResponse] = []
    for code, phase, match in rows:
        state = code.estado
        if (
            state == "VALIDO"
            and code.fecha_vencimiento is not None
            and as_mexico_city(code.fecha_vencimiento) <= now
        ):
            state = "VENCIDO"
        rounds.append(
            RecompensaRondaResponse(
                fase_id=phase.id,
                tipo_fase=phase.tipo_fase,
                ronda=phase.nombre,
                orden_fase=phase.orden,
                estado_codigo=state,
                codigo=code.codigo if state == "VALIDO" else None,
                fecha_vencimiento=(
                    code.fecha_vencimiento if state != "RETENIDO" else None
                ),
                fecha_reclamo=code.fecha_reclamo,
                partido_id=code.partido_id,
                partido=(
                    f"{club_name(match.equipo_local_slug)} vs "
                    f"{club_name(match.equipo_visitante_slug)}"
                    if match
                    else "Partido de Liguilla"
                ),
                equipo_local_slug=match.equipo_local_slug if match else None,
                equipo_visitante_slug=(
                    match.equipo_visitante_slug if match else None
                ),
                juego_serie=code.juego_serie,
                fecha=match.fecha_hora_inicio if match else None,
            )
        )
    return rounds
