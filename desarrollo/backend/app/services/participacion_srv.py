from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timezone import (
    as_mexico_city,
    is_within_business_hours,
    now_mexico_city,
)
from app.models import (
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
)
from app.services.partidos_srv import is_liguilla_phase


PREDICTION_CUTOFF = timedelta(minutes=30)
RESOLVED_MATCH_STATES = frozenset(
    {"FINALIZADO_RETENIDO", "CERRADO_ENVIADO", "SUSPENDIDO"}
)
BusinessOperationalStatus = Literal[
    "ABIERTO", "CERRADO", "DESHABILITADO_MANUALMENTE"
]


def validate_browser_token(token: UUID) -> UUID:
    if token.version != 4:
        raise ValueError("X-Browser-Token debe ser un UUID v4.")
    return token


def validate_goals(goles_local: int, goles_visitante: int) -> None:
    if (
        isinstance(goles_local, bool)
        or isinstance(goles_visitante, bool)
        or not isinstance(goles_local, int)
        or not isinstance(goles_visitante, int)
        or not 0 <= goles_local <= 15
        or not 0 <= goles_visitante <= 15
    ):
        raise ValueError("Cada marcador debe ser un entero entre 0 y 15.")


def is_prediction_open(
    kickoff: datetime,
    at: datetime | None = None,
) -> bool:
    current = at or now_mexico_city()
    kickoff = as_mexico_city(kickoff)
    current = as_mexico_city(current)
    return current < kickoff - PREDICTION_CUTOFF


def is_business_open(
    business: Negocio,
    at: datetime | None = None,
) -> bool:
    return bool(
        business.habilitado_manual
        and is_within_business_hours(
            business.hora_inicio_participacion,
            business.hora_fin_participacion,
            at,
        )
    )


def business_operational_status(
    business: Negocio,
    at: datetime | None = None,
) -> BusinessOperationalStatus:
    if not business.habilitado_manual:
        return "DESHABILITADO_MANUALMENTE"
    if is_business_open(business, at):
        return "ABIERTO"
    return "CERRADO"


def get_business(session: Session, slug: str) -> Negocio:
    business = session.scalar(select(Negocio).where(Negocio.slug == slug))
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Negocio no encontrado.",
        )
    return business


def get_participant(
    session: Session,
    business_id: UUID,
    browser_token: UUID,
    *,
    required: bool = True,
) -> ParticipanteAnonimo | None:
    participant = session.scalar(
        select(ParticipanteAnonimo).where(
            ParticipanteAnonimo.negocio_id == business_id,
            ParticipanteAnonimo.browser_token == validate_browser_token(browser_token),
        )
    )
    if required and (participant is None or not participant.acepto_reglas):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Debes aceptar las reglas antes de continuar.",
        )
    return participant


def get_active_liguilla_phase(session: Session) -> FaseTorneo | None:
    phases = session.scalars(
        select(FaseTorneo)
        .where(FaseTorneo.activa.is_(True))
        .order_by(FaseTorneo.orden.desc())
    )
    loose_round_names = {"cuartos de final", "semifinal", "final"}
    return next(
        (
            phase
            for phase in phases
            if is_liguilla_phase(phase)
            and phase.torneo.strip().casefold() not in loose_round_names
        ),
        None,
    )


def save_prediction(
    session: Session,
    business: Negocio,
    participant: ParticipanteAnonimo,
    match: Partido,
    goles_local: int,
    goles_visitante: int,
) -> Pronostico:
    validate_goals(goles_local, goles_visitante)

    if not match.habilitado_promocion or match.estado != "PROGRAMADO":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Partido no habilitado para la promoción.",
        )
    phase = session.get(FaseTorneo, match.fase_id)
    if phase is None or not phase.activa or not is_liguilla_phase(phase):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo se permiten pronósticos de la fase activa de Liguilla.",
        )
    now = now_mexico_city()
    if not is_business_open(business, now):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El negocio no está disponible para participar en este horario.",
        )
    if not is_prediction_open(match.fecha_hora_inicio, now):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El plazo para pronosticar este partido ha cerrado.",
        )

    prediction = session.scalar(
        select(Pronostico).where(
            Pronostico.participante_id == participant.id,
            Pronostico.partido_id == match.id,
        )
    )
    if prediction is None:
        prediction = Pronostico(
            participante_id=participant.id,
            partido_id=match.id,
            goles_local=goles_local,
            goles_visitante=goles_visitante,
        )
        session.add(prediction)
    else:
        prediction.goles_local = goles_local
        prediction.goles_visitante = goles_visitante
    session.commit()
    session.refresh(prediction)
    return prediction


def active_phase_matches(session: Session) -> list[Partido]:
    phase = get_active_liguilla_phase(session)
    if phase is None:
        return []
    return list(
        session.scalars(
            select(Partido)
            .where(
                Partido.fase_id == phase.id,
                Partido.habilitado_promocion.is_(True),
            )
            .order_by(Partido.fecha_hora_inicio)
        )
    )


def hide_resolved_history(
    session: Session,
    participant_id: UUID,
    *,
    phase_ids: list[UUID] | None = None,
) -> int:
    if phase_ids is not None and not phase_ids:
        return 0
    predictions = session.scalars(
        select(Pronostico)
        .join(Partido, Partido.id == Pronostico.partido_id)
        .join(FaseTorneo, FaseTorneo.id == Partido.fase_id)
        .where(
            Pronostico.participante_id == participant_id,
            Pronostico.visible_en_historial.is_(True),
            Partido.estado.in_(RESOLVED_MATCH_STATES),
            Pronostico.acertado.is_(False),
            *([FaseTorneo.id.in_(phase_ids)] if phase_ids is not None else []),
        )
    ).all()
    for prediction in predictions:
        prediction.visible_en_historial = False
    session.commit()
    return len(predictions)
