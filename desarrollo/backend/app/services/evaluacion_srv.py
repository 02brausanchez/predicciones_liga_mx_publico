import secrets
from collections import defaultdict
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.timezone import now_mexico_city
from app.models import (
    CodigoRecompensa,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
)


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def is_exact_prediction(
    predicted_local: int,
    predicted_visitor: int,
    final_local: int,
    final_visitor: int,
) -> bool:
    return predicted_local == final_local and predicted_visitor == final_visitor


def generate_reward_code(existing_codes: set[str] | None = None) -> str:
    used = existing_codes or set()
    for _ in range(1000):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))
        if code not in used:
            return code
    raise RuntimeError("No fue posible generar un código de recompensa único.")


def evaluate_match(session: Session, match: Partido) -> dict[str, int]:
    """Evalúa pronósticos con el marcador regular (`goles_*_final`).

    El tiempo extra y los penales de la Final solo desempatan la serie
    (RN-22); nunca se suman al marcador que se compara con los pronósticos.
    """
    if match.estado == "CERRADO_ENVIADO":
        raise ValueError("El resultado ya fue liberado y no puede modificarse.")

    session.execute(
        delete(CodigoRecompensa).where(
            CodigoRecompensa.partido_id == match.id,
            CodigoRecompensa.estado == "RETENIDO",
        )
    )
    if match.estado == "SUSPENDIDO":
        session.execute(
            update(Pronostico)
            .where(Pronostico.partido_id == match.id)
            .values(acertado=False)
        )
        return {}
    if match.goles_local_final is None or match.goles_visitante_final is None:
        raise ValueError("El marcador final debe estar completo.")

    predictions = session.execute(
        select(Pronostico, ParticipanteAnonimo)
        .join(
            ParticipanteAnonimo,
            ParticipanteAnonimo.id == Pronostico.participante_id,
        )
        .where(Pronostico.partido_id == match.id)
    ).all()
    counts: dict[str, int] = defaultdict(int)
    reserved_by_business: dict[UUID, set[str]] = defaultdict(set)
    for prediction, participant in predictions:
        exact = is_exact_prediction(
            prediction.goles_local,
            prediction.goles_visitante,
            match.goles_local_final,
            match.goles_visitante_final,
        )
        prediction.acertado = exact
        if not exact:
            continue

        # RN-13: un código por participante en cada (ronda, juego de serie).
        # Ganar en la Ida nunca bloquea el código de la Vuelta, y acertar
        # varios partidos de la misma Ida (o Vuelta) no genera duplicados.
        already_awarded = session.scalar(
            select(CodigoRecompensa.id).where(
                CodigoRecompensa.negocio_id == participant.negocio_id,
                CodigoRecompensa.fase_id == match.fase_id,
                CodigoRecompensa.participante_id == participant.id,
                CodigoRecompensa.juego_serie == match.juego_serie,
            )
        )
        if already_awarded is not None:
            continue

        existing = reserved_by_business[participant.negocio_id]
        while True:
            code = generate_reward_code(existing)
            collision = session.scalar(
                select(CodigoRecompensa.id).where(
                    CodigoRecompensa.negocio_id == participant.negocio_id,
                    CodigoRecompensa.codigo == code,
                )
            )
            if collision is None:
                break
            existing.add(code)
        existing.add(code)
        session.add(
            CodigoRecompensa(
                negocio_id=participant.negocio_id,
                fase_id=match.fase_id,
                participante_id=participant.id,
                partido_id=match.id,
                juego_serie=match.juego_serie,
                codigo=code,
                estado="RETENIDO",
            )
        )
        business_slug = session.scalar(
            select(Negocio.slug).where(Negocio.id == participant.negocio_id)
        )
        if business_slug:
            counts[business_slug] += 1

    match.estado = "FINALIZADO_RETENIDO"
    session.flush()
    return dict(counts)


def expiration_at(sent_at: datetime) -> datetime:
    return sent_at + timedelta(days=7)


def is_reward_expired(
    sent_at: datetime,
    at: datetime,
) -> bool:
    return at >= expiration_at(sent_at)


def expire_rewards(
    session: Session,
    at: datetime | None = None,
) -> int:
    current_time = at or now_mexico_city()
    result = session.execute(
        update(CodigoRecompensa)
        .where(
            CodigoRecompensa.estado == "VALIDO",
            CodigoRecompensa.fecha_vencimiento.is_not(None),
            CodigoRecompensa.fecha_vencimiento <= current_time,
        )
        .values(estado="VENCIDO")
    )
    session.commit()
    return result.rowcount or 0
