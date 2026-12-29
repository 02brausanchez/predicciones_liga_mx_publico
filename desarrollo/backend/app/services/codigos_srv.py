import re
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.timezone import as_mexico_city, now_mexico_city
from app.models import CodigoRecompensa, FaseTorneo, Partido, Negocio
from app.services.participacion_srv import get_active_liguilla_phase
from app.services.push_srv import club_name
from app.schemas.codigos import (
    CanjeOfflineEvent,
    CodigoResponse,
    GanadorCodigosResponse,
    ResultadoOfflineResponse,
)


CODE_PATTERN = re.compile(r"^[A-HJ-NP-Z2-9]{5}$")
RELEASED_STATES = ("VALIDO", "RECLAMADO", "VENCIDO")


def normalize_code(value: str) -> str:
    return value.strip().upper()


def get_staff_business(session: Session, claims: dict) -> Negocio:
    if claims.get("rol") != "ENCARGADO":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere el rol ENCARGADO.",
        )
    try:
        business_id = UUID(str(claims.get("negocio_id")))
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La sesión no tiene un establecimiento autorizado.",
        ) from error
    business = session.get(Negocio, business_id)
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El establecimiento de la sesión ya no está disponible.",
        )
    return business


def _effective_status(code: CodigoRecompensa, at: datetime) -> str:
    if code.estado == "VALIDO" and code.fecha_vencimiento is not None:
        expires_at = as_mexico_city(code.fecha_vencimiento)
        if expires_at <= as_mexico_city(at):
            code.estado = "VENCIDO"
    return code.estado


def _response(
    code: CodigoRecompensa | None,
    business: Negocio,
    *,
    at: datetime | None = None,
) -> CodigoResponse:
    if code is None:
        return CodigoResponse(
            codigo="",
            estado="NO_VALIDO",
            descripcion_premio=business.descripcion_premio,
            compra_minima=business.compra_minima,
        )
    state = _effective_status(code, at or now_mexico_city())
    return CodigoResponse(
        codigo=code.codigo,
        estado=state,  # type: ignore[arg-type]
        descripcion_premio=business.descripcion_premio,
        compra_minima=business.compra_minima,
        fecha_vencimiento=code.fecha_vencimiento,
        fecha_reclamo=code.fecha_reclamo,
    )


MASKED_CODE = "*****"


def _with_match_context(
    session: Session,
    item: CodigoResponse,
    code: CodigoRecompensa,
    *,
    masked: bool,
) -> CodigoResponse:
    match = session.get(Partido, code.partido_id) if code.partido_id else None
    phase = session.get(FaseTorneo, code.fase_id)
    return item.model_copy(update={
        "codigo": MASKED_CODE if masked else code.codigo,
        "ronda": phase.nombre if phase else "",
        "tipo_fase": phase.tipo_fase if phase else None,
        "partido": (
            f"{club_name(match.equipo_local_slug)} vs "
            f"{club_name(match.equipo_visitante_slug)}"
            if match
            else ""
        ),
        "equipo_local_slug": match.equipo_local_slug if match else None,
        "equipo_visitante_slug": match.equipo_visitante_slug if match else None,
        "juego_serie": code.juego_serie,
        "fecha_partido": match.fecha_hora_inicio if match else None,
        "partido_id": match.id if match else None,
        "fase_id": code.fase_id,
    })


def active_tournament_context(session: Session) -> dict:
    """Identificador estable de la Liguilla activa (su primera ronda)."""
    from app.services.modo_controlado_srv import round_of, tournament_phases

    active_phase = get_active_liguilla_phase(session)
    if active_phase is None:
        return {}
    phases = tournament_phases(session, active_phase.torneo)
    first = min(phases.values(), key=lambda phase: (phase.orden, str(phase.id)), default=active_phase)
    kind = round_of(active_phase)
    return {
        "torneo_id": first.id,
        "torneo": active_phase.torneo,
        "fase_activa_id": active_phase.id,
        "ronda_activa": kind if kind in {"CUARTOS_FINAL", "SEMIFINAL", "FINAL"} else None,
    }


def list_released_codes(
    session: Session,
    business: Negocio,
    *,
    include_codes: bool = False,
) -> list[GanadorCodigosResponse]:
    at = now_mexico_city()
    active_phase = get_active_liguilla_phase(session)
    rows = session.execute(
        select(CodigoRecompensa)
        .join(FaseTorneo, FaseTorneo.id == CodigoRecompensa.fase_id)
        .where(
            CodigoRecompensa.negocio_id == business.id,
            CodigoRecompensa.estado.in_(RELEASED_STATES),
            FaseTorneo.torneo == active_phase.torneo if active_phase else False,
        )
        .order_by(
            CodigoRecompensa.participante_id,
            FaseTorneo.orden,
            CodigoRecompensa.juego_serie,
            CodigoRecompensa.fecha_envio,
        )
    ).scalars().all()
    grouped: dict[UUID, list[CodigoResponse]] = {}
    changed = False
    for code in rows:
        was_valid = code.estado == "VALIDO"
        state = _effective_status(code, at)
        changed = changed or (was_valid and state == "VENCIDO")
        if state not in RELEASED_STATES:
            continue
        item = _with_match_context(
            session,
            _response(code, business, at=at),
            code,
            # La lista del encargado nunca muestra el código (RF-10). Solo la
            # caché offline (/codigos/offline) lo necesita para validar sin red.
            masked=not include_codes,
        )
        grouped.setdefault(code.participante_id, []).append(item)
    if changed:
        session.commit()
    return [
        GanadorCodigosResponse(participante_id=participant_id, codigos=codes)
        for participant_id, codes in grouped.items()
    ]


def validate_reward_code(
    session: Session,
    business: Negocio,
    value: str,
) -> CodigoResponse:
    normalized = normalize_code(value)
    code = None
    if CODE_PATTERN.fullmatch(normalized):
        code = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.negocio_id == business.id,
                CodigoRecompensa.codigo == normalized,
                CodigoRecompensa.estado.in_(RELEASED_STATES),
            )
        )
    was_valid = code is not None and code.estado == "VALIDO"
    response = _response(code, business)
    if code is not None:
        # El encargado ya escribió el código: se devuelve normalizado junto con
        # la ronda y el partido en que se ganó.
        response = _with_match_context(session, response, code, masked=False)
    if was_valid and response.estado == "VENCIDO":
        session.commit()
    return response.model_copy(update={"codigo": normalized})


def redeem_reward_code(
    session: Session,
    business: Negocio,
    value: str,
) -> CodigoRecompensa:
    normalized = normalize_code(value)
    if not CODE_PATTERN.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Código no válido para este establecimiento.",
        )
    code = session.scalar(
        select(CodigoRecompensa)
        .where(
            CodigoRecompensa.negocio_id == business.id,
            CodigoRecompensa.codigo == normalized,
            CodigoRecompensa.estado.in_(RELEASED_STATES),
        )
        .with_for_update()
    )
    if code is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Código no válido para este establecimiento.",
        )
    state = _effective_status(code, now_mexico_city())
    if state == "VENCIDO":
        session.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El código está vencido.",
        )
    if state != "VALIDO":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El código ya fue reclamado o no se encuentra vigente.",
        )
    code.estado = "RECLAMADO"
    code.fecha_reclamo = now_mexico_city()
    code.origen_canje = "ONLINE"
    session.commit()
    session.refresh(code)
    return code


def _offline_result(
    event: CanjeOfflineEvent,
    result: str,
    state: str,
    *,
    claimed_at: datetime | None = None,
    idempotent: bool = False,
) -> ResultadoOfflineResponse:
    return ResultadoOfflineResponse(
        evento_canje_id=event.evento_canje_id,
        codigo=normalize_code(event.codigo),
        resultado=result,  # type: ignore[arg-type]
        estado_codigo=state,  # type: ignore[arg-type]
        fecha_reclamo=claimed_at,
        idempotente=idempotent,
    )


def sync_offline_redemptions(
    session: Session,
    business: Negocio,
    events: list[CanjeOfflineEvent],
) -> list[ResultadoOfflineResponse]:
    for event in events:
        if event.negocio_slug != business.slug:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="La cola contiene un evento de otro establecimiento.",
            )

    now = now_mexico_city()
    results: list[ResultadoOfflineResponse] = []
    for event in events:
        normalized = normalize_code(event.codigo)
        if not CODE_PATTERN.fullmatch(normalized):
            results.append(_offline_result(event, "CONFLICTO", "NO_VALIDO"))
            continue

        prior_event = session.scalar(
            select(CodigoRecompensa).where(
                CodigoRecompensa.evento_canje_id == event.evento_canje_id
            )
        )
        if prior_event is not None:
            same_event = (
                prior_event.negocio_id == business.id
                and prior_event.codigo == normalized
                and prior_event.fecha_local is not None
                and as_mexico_city(prior_event.fecha_local)
                == as_mexico_city(event.fecha_local)
            )
            if same_event and prior_event.estado == "RECLAMADO":
                results.append(
                    _offline_result(
                        event,
                        "CONFIRMADO",
                        "RECLAMADO",
                        claimed_at=prior_event.fecha_reclamo,
                        idempotent=True,
                    )
                )
            else:
                results.append(
                    _offline_result(event, "CONFLICTO", "NO_VALIDO")
                )
            continue

        code = session.scalar(
            select(CodigoRecompensa)
            .where(
                CodigoRecompensa.negocio_id == business.id,
                CodigoRecompensa.codigo == normalized,
                CodigoRecompensa.estado.in_(RELEASED_STATES),
            )
            .with_for_update()
        )
        if code is None:
            results.append(_offline_result(event, "CONFLICTO", "NO_VALIDO"))
            continue
        state = _effective_status(code, now)
        if state != "VALIDO":
            results.append(_offline_result(event, "CONFLICTO", state))
            continue

        try:
            with session.begin_nested():
                code.estado = "RECLAMADO"
                code.fecha_reclamo = now
                code.fecha_local = as_mexico_city(event.fecha_local)
                code.evento_canje_id = event.evento_canje_id
                code.origen_canje = "OFFLINE"
                session.flush()
        except IntegrityError:
            prior_event = session.scalar(
                select(CodigoRecompensa).where(
                    CodigoRecompensa.evento_canje_id == event.evento_canje_id
                )
            )
            if (
                prior_event is not None
                and prior_event.negocio_id == business.id
                and prior_event.codigo == normalized
            ):
                results.append(
                    _offline_result(
                        event,
                        "CONFIRMADO",
                        "RECLAMADO",
                        claimed_at=prior_event.fecha_reclamo,
                        idempotent=True,
                    )
                )
                continue
            results.append(_offline_result(event, "CONFLICTO", "NO_VALIDO"))
            continue
        results.append(
            _offline_result(
                event,
                "CONFIRMADO",
                "RECLAMADO",
                claimed_at=code.fecha_reclamo,
            )
        )

    session.commit()
    return results
