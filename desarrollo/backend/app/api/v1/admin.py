import logging
from datetime import timedelta
from typing import Annotated
from uuid import UUID, uuid4

import jwt
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.rate_limit import login_rate_limiter, staff_account_key
from app.core.database import get_db
from app.core.security import (
    decode_access_token,
    hash_master_password,
    hash_pin,
    verify_master_password,
)
from app.core.timezone import as_mexico_city, now_mexico_city
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
    UsuarioPersonal,
)
from app.schemas.admin import (
    ActivarFaseLiguillaRequest,
    CrearTorneoLiguillaRequest,
    DisponibilidadNegocioRequest,
    DisponibilidadNegocioResponse,
    CredencialesUpdateRequest,
    EliminarFaseLiguillaResponse,
    EliminarPartidoResponse,
    EnviarCodigosResponse,
    EstadoModoControladoResponse,
    FaseLiguillaAdminResponse,
    FaseLiguillaResponse,
    HabilitarPartidoRequest,
    PartidoAdminResponse,
    PartidoAdminUpdateRequest,
    PartidoManualRequest,
    PartidoResultadoRequest,
    PurgarPruebasRequest,
    PurgarPruebasResponse,
    SincronizarApiRequest,
    SuscripcionPushRequest,
    ResumenRondaLiguillaResponse,
    ResumenTorneoLiguillaResponse,
    TorneoLiguillaResponse,
)
from app.services.api_deportiva_srv import (
    get_sync_status,
    sync_matches,
    sync_matches_detailed,
)
from app.services.modo_controlado_srv import (
    ControlledModeError,
    clear_tournament_matches,
    controlled_next_round,
    controlled_quarterfinals,
    controlled_status,
    create_test_tournament,
    delete_tournament,
    liguilla_conflict,
    purge_test_data,
)
from app.services.evaluacion_srv import evaluate_match, expiration_at
from app.services.participacion_srv import (
    business_operational_status,
    get_active_liguilla_phase,
    get_business,
)
from app.services.partidos_srv import is_liguilla_phase
from app.services.push_srv import (
    notify_match_participants,
    save_subscription,
    send_test_notification,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])

_LIGUILLA_PHASES = {
    "CUARTOS_FINAL": ("Cuartos de Final", 1),
    "SEMIFINAL": ("Semifinal", 2),
    "FINAL": ("Final", 3),
}


def require_admin(
    authorization: str | None = Header(default=None),
) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere autenticación.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(authorization[7:])
    except (jwt.InvalidTokenError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    if claims.get("rol") != "ADMINISTRADOR":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere el rol ADMINISTRADOR.",
        )
    return claims


def _phase_response(phase: FaseTorneo) -> FaseLiguillaResponse:
    return FaseLiguillaResponse(
        fase_id=phase.id,
        nombre=phase.nombre,
        torneo=phase.torneo,
        orden=phase.orden,
        tipo_fase=phase.tipo_fase,
        es_promocional=phase.es_promocional,
        activa=phase.activa,
    )


def _tournament_name(nombre: str, tipo_fase: str) -> str:
    round_name, _ = _LIGUILLA_PHASES[tipo_fase]
    prefix, separator, suffix = nombre.rpartition(" - ")
    if separator and suffix.casefold() == round_name.casefold() and prefix.strip():
        return prefix.strip()
    return nombre


def _match_or_404(session: Session, match_id: UUID) -> Partido:
    match = session.get(Partido, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado.")
    phase = session.get(FaseTorneo, match.fase_id)
    if phase is None or not is_liguilla_phase(phase):
        raise HTTPException(status_code=404, detail="Partido de Liguilla no encontrado.")
    return match


def _is_loose_round_name(name: str) -> bool:
    return name.strip().casefold() in {
        label.casefold() for label, _ in _LIGUILLA_PHASES.values()
    }


def _tournament_for_id(session: Session, torneo_id: UUID) -> str:
    phase = session.get(FaseTorneo, torneo_id)
    if (
        phase is None
        or not is_liguilla_phase(phase)
        or _is_loose_round_name(phase.torneo)
    ):
        raise HTTPException(status_code=404, detail="Liguilla no encontrada.")
    return phase.torneo


def _match_in_scope(
    session: Session,
    match_id: UUID,
    torneo_id: UUID | None,
    tipo_fase: str | None,
) -> Partido:
    match = _match_or_404(session, match_id)
    phase = session.get(FaseTorneo, match.fase_id)
    assert phase is not None

    if torneo_id is None:
        active_phase = get_active_liguilla_phase(session)
        if active_phase is None or phase.torneo != active_phase.torneo:
            raise HTTPException(
                status_code=404, detail="Partido fuera de la Liguilla activa."
            )
    elif phase.torneo != _tournament_for_id(session, torneo_id):
        raise HTTPException(
            status_code=404, detail="Partido fuera de la Liguilla seleccionada."
        )

    if tipo_fase is not None and phase.tipo_fase != tipo_fase:
        raise HTTPException(
            status_code=404, detail="Partido fuera de la ronda seleccionada."
        )
    return match


@router.get(
    "/negocios",
    response_model=list[DisponibilidadNegocioResponse],
)
def listar_disponibilidad_negocios(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> list[DisponibilidadNegocioResponse]:
    at = now_mexico_city()
    return [
        DisponibilidadNegocioResponse(
            negocio_slug=business.slug,
            nombre=business.nombre,
            habilitado_manual=business.habilitado_manual,
            estado_operativo=business_operational_status(business, at),
        )
        for business in session.scalars(select(Negocio).order_by(Negocio.slug))
    ]


@router.patch(
    "/negocios/{negocio_slug}/disponibilidad",
    response_model=DisponibilidadNegocioResponse,
)
def actualizar_disponibilidad_negocio(
    negocio_slug: str,
    payload: DisponibilidadNegocioRequest,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> DisponibilidadNegocioResponse:
    business = get_business(session, negocio_slug)
    business.habilitado_manual = payload.habilitado_manual
    session.commit()
    return DisponibilidadNegocioResponse(
        negocio_slug=business.slug,
        nombre=business.nombre,
        habilitado_manual=business.habilitado_manual,
        estado_operativo=business_operational_status(
            business, now_mexico_city()
        ),
    )


@router.put("/credenciales")
def actualizar_credenciales(
    payload: CredencialesUpdateRequest,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> dict[str, list[str]]:
    admin = session.scalar(
        select(UsuarioPersonal).where(
            UsuarioPersonal.rol == "ADMINISTRADOR",
            UsuarioPersonal.negocio_id.is_(None),
        )
    )
    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No existe una cuenta de administrador.",
        )
    if payload.contrasena_actual_admin and not verify_master_password(
        payload.contrasena_actual_admin,
        admin.credencial_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La contraseña actual del administrador es incorrecta.",
        )

    updated: list[str] = []
    if payload.contrasena_nueva_admin:
        admin.credencial_hash = hash_master_password(
            payload.contrasena_nueva_admin
        )
        admin.intentos_fallidos = 0
        admin.bloqueado_hasta = None
        updated.append("ADMINISTRADOR")

    for slug, pin in (
        ("los-peques", payload.pin_los_peques),
        ("el-nuevo-milenio", payload.pin_el_nuevo_milenio),
    ):
        if pin is None:
            continue
        business = get_business(session, slug)
        account = session.scalar(
            select(UsuarioPersonal).where(
                UsuarioPersonal.rol == "ENCARGADO",
                UsuarioPersonal.negocio_id == business.id,
            )
        )
        if account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe una cuenta de encargado para {slug}.",
            )
        account.credencial_hash = hash_pin(pin)
        account.intentos_fallidos = 0
        account.bloqueado_hasta = None
        updated.append(slug)

    session.commit()
    # Los bloqueos temporales del limitador de login se levantan con la nueva
    # credencial (PI-08: el encargado entra con el PIN nuevo tras el cambio).
    for account in updated:
        login_rate_limiter.reset_account(
            staff_account_key(
                "ADMINISTRADOR" if account == "ADMINISTRADOR" else "ENCARGADO",
                None if account == "ADMINISTRADOR" else account,
            )
        )
    logging.getLogger("app.security").warning(
        "credenciales_actualizadas cuentas=%s", ",".join(updated)
    )
    return {"credenciales_actualizadas": updated}


@router.get(
    "/fases/activa",
    response_model=FaseLiguillaResponse | None,
)
def obtener_fase_liguilla_activa(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> FaseLiguillaResponse | None:
    phase = get_active_liguilla_phase(session)
    return _phase_response(phase) if phase is not None else None


@router.get(
    "/liguilla/fases",
    response_model=list[FaseLiguillaAdminResponse],
)
def listar_fases_liguilla(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> list[FaseLiguillaAdminResponse]:
    phases = [
        phase
        for phase in session.scalars(
            select(FaseTorneo).order_by(
                FaseTorneo.torneo, FaseTorneo.orden, FaseTorneo.nombre
            )
        )
        if is_liguilla_phase(phase)
    ]
    phase_ids = [phase.id for phase in phases]
    matches_by_phase: dict[UUID, int] = {}
    if phase_ids:
        counts = session.execute(
            select(Partido.fase_id, func.count(Partido.id))
            .where(Partido.fase_id.in_(phase_ids))
            .group_by(Partido.fase_id)
        )
        matches_by_phase = {phase_id: count for phase_id, count in counts}
    return [
        FaseLiguillaAdminResponse(
            **_phase_response(phase).model_dump(),
            cantidad_partidos=matches_by_phase.get(phase.id, 0),
        )
        for phase in phases
    ]


def _round_for_tournament(tournament: str, round_type: str) -> FaseTorneo | None:
    round_name, order = _LIGUILLA_PHASES[round_type]
    return FaseTorneo(
        nombre=round_name,
        torneo=tournament,
        orden=order,
        activa=False,
        tipo_fase=round_type,
        es_promocional=True,
    )


@router.get("/liguilla/torneos", response_model=list[TorneoLiguillaResponse])
def listar_torneos_liguilla(
    _: dict = Depends(require_admin), session: Session = Depends(get_db)
) -> list[TorneoLiguillaResponse]:
    phases = [
        phase for phase in session.scalars(
            select(FaseTorneo).order_by(FaseTorneo.torneo, FaseTorneo.orden)
        ) if is_liguilla_phase(phase) and not _is_loose_round_name(phase.torneo)
    ]
    grouped: dict[str, list[FaseTorneo]] = {}
    for phase in phases:
        grouped.setdefault(phase.torneo, []).append(phase)
    return [
        TorneoLiguillaResponse(
            torneo_id=items[0].id,
            nombre=name,
            ronda_activa=next((item.tipo_fase for item in items if item.activa), None),
            fases=[
                FaseLiguillaAdminResponse(
                    **_phase_response(item).model_dump(),
                    cantidad_partidos=session.scalar(
                        select(func.count(Partido.id)).where(Partido.fase_id == item.id)
                    ) or 0,
                ) for item in items
            ],
        ) for name, items in grouped.items()
    ]


@router.post(
    "/liguilla/torneos", response_model=TorneoLiguillaResponse,
    status_code=status.HTTP_201_CREATED,
)
def crear_torneo_liguilla(
    payload: CrearTorneoLiguillaRequest,
    _: dict = Depends(require_admin), session: Session = Depends(get_db),
) -> TorneoLiguillaResponse:
    exists = session.scalar(
        select(FaseTorneo.id).where(FaseTorneo.torneo == payload.nombre).limit(1)
    )
    if exists:
        raise HTTPException(status_code=409, detail="Ya existe una Liguilla con ese nombre.")
    phases = [_round_for_tournament(payload.nombre, kind) for kind in _LIGUILLA_PHASES]
    session.add_all(phases)
    session.commit()
    for phase in phases:
        session.refresh(phase)
    return TorneoLiguillaResponse(
        torneo_id=phases[0].id,
        nombre=payload.nombre,
        ronda_activa=None,
        fases=[FaseLiguillaAdminResponse(**_phase_response(item).model_dump(), cantidad_partidos=0) for item in phases],
    )


@router.get(
    "/liguilla/torneos/{torneo_id}/resumen",
    response_model=ResumenTorneoLiguillaResponse,
)
def resumen_torneo_liguilla(
    torneo_id: UUID, _: dict = Depends(require_admin), session: Session = Depends(get_db)
) -> ResumenTorneoLiguillaResponse:
    selected = session.get(FaseTorneo, torneo_id)
    if selected is None or not is_liguilla_phase(selected):
        raise HTTPException(status_code=404, detail="Liguilla no encontrada.")
    phases = list(session.scalars(
        select(FaseTorneo).where(FaseTorneo.torneo == selected.torneo)
        .order_by(FaseTorneo.orden)
    ))
    rounds = []
    for phase in phases:
        match_ids = select(Partido.id).where(Partido.fase_id == phase.id)
        rounds.append(ResumenRondaLiguillaResponse(
            **_phase_response(phase).model_dump(),
            cantidad_partidos=session.scalar(select(func.count(Partido.id)).where(Partido.fase_id == phase.id)) or 0,
            partidos_programados=session.scalar(select(func.count(Partido.id)).where(Partido.fase_id == phase.id, Partido.estado == "PROGRAMADO")) or 0,
            partidos_finalizados=session.scalar(select(func.count(Partido.id)).where(Partido.fase_id == phase.id, Partido.estado != "PROGRAMADO")) or 0,
            pronosticos=session.scalar(select(func.count(Pronostico.id)).where(Pronostico.partido_id.in_(match_ids))) or 0,
            recompensas=session.scalar(select(func.count(CodigoRecompensa.id)).where(CodigoRecompensa.fase_id == phase.id)) or 0,
        ))
    return ResumenTorneoLiguillaResponse(
        torneo_id=selected.id, nombre=selected.torneo, rondas=rounds
    )


@router.post(
    "/liguilla/torneos/{torneo_id}/activar-ronda",
    response_model=FaseLiguillaResponse,
)
def activar_ronda_torneo(
    torneo_id: UUID,
    payload: ActivarFaseLiguillaRequest,
    _: dict = Depends(require_admin), session: Session = Depends(get_db),
) -> FaseLiguillaResponse:
    selected = session.get(FaseTorneo, torneo_id)
    if selected is None or not is_liguilla_phase(selected):
        raise HTTPException(status_code=404, detail="Liguilla no encontrada.")
    phase = session.scalar(select(FaseTorneo).where(
        FaseTorneo.torneo == selected.torneo, FaseTorneo.tipo_fase == payload.tipo_fase
    ))
    if phase is None:
        phase = _round_for_tournament(selected.torneo, payload.tipo_fase)
        session.add(phase)
    session.execute(update(FaseTorneo).where(FaseTorneo.activa.is_(True)).values(activa=False))
    phase.activa = True
    session.commit()
    session.refresh(phase)
    return _phase_response(phase)


@router.post(
    "/fases/activar",
    response_model=FaseLiguillaResponse,
)
def activar_fase_liguilla(
    payload: ActivarFaseLiguillaRequest,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> FaseLiguillaResponse:
    _, order = _LIGUILLA_PHASES[payload.tipo_fase]
    phase = session.scalar(
        select(FaseTorneo)
        .where(FaseTorneo.nombre == payload.nombre)
        .limit(1)
    )
    if phase is not None and phase.tipo_fase not in (None, payload.tipo_fase):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El nombre ya está asociado a otra ronda de Liguilla.",
        )

    session.execute(
        update(FaseTorneo)
        .where(FaseTorneo.activa.is_(True))
        .values(activa=False)
    )
    if phase is None:
        tournament_name = _tournament_name(payload.nombre, payload.tipo_fase)
        phase = FaseTorneo(
            nombre=payload.nombre,
            torneo=tournament_name,
            orden=order,
            activa=True,
            tipo_fase=payload.tipo_fase,
            es_promocional=True,
        )
        session.add(phase)
    else:
        phase.torneo = _tournament_name(payload.nombre, payload.tipo_fase)
        phase.orden = order
        phase.tipo_fase = payload.tipo_fase
        phase.es_promocional = True
        phase.activa = True
    session.commit()
    session.refresh(phase)
    return _phase_response(phase)


@router.get("/partidos", response_model=list[PartidoAdminResponse])
def listar_partidos_admin(
    juego_serie: Annotated[str | None, Query(pattern="^(IDA|VUELTA)$")] = None,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> list[PartidoAdminResponse]:
    if torneo_id is None:
        active_phase = get_active_liguilla_phase(session)
        if active_phase is None or _is_loose_round_name(active_phase.torneo):
            return []
        tournament_name = active_phase.torneo
    else:
        tournament_name = _tournament_for_id(session, torneo_id)

    statement = (
        select(Partido)
        .join(FaseTorneo, Partido.fase_id == FaseTorneo.id)
        .where(FaseTorneo.torneo == tournament_name)
    )
    if tipo_fase:
        statement = statement.where(FaseTorneo.tipo_fase == tipo_fase)
    if juego_serie:
        statement = statement.where(Partido.juego_serie == juego_serie)
    matches = session.scalars(statement).all()
    grouped: dict[tuple[UUID, str, str], list[PartidoAdminResponse]] = {}
    businesses = {business.id: business.slug for business in session.scalars(select(Negocio))}
    for match in matches:
        phase = session.get(FaseTorneo, match.fase_id)
        if phase is None or not is_liguilla_phase(phase):
            continue
        exact_winners = session.execute(
            select(ParticipanteAnonimo.negocio_id, func.count(Pronostico.id))
            .join(Pronostico, Pronostico.participante_id == ParticipanteAnonimo.id)
            .where(
                Pronostico.partido_id == match.id,
                Pronostico.acertado.is_(True),
            )
            .group_by(ParticipanteAnonimo.negocio_id)
        ).all()
        held_codes = session.execute(
            select(CodigoRecompensa.negocio_id, func.count(CodigoRecompensa.id))
            .where(
                CodigoRecompensa.partido_id == match.id,
                CodigoRecompensa.estado == "RETENIDO",
            )
            .group_by(CodigoRecompensa.negocio_id)
        ).all()
        response = PartidoAdminResponse(
                partido_id=match.id,
                fase_id=match.fase_id,
                fase_nombre=phase.nombre,
                juego_serie=match.juego_serie,
                equipo_local_slug=match.equipo_local_slug,
                equipo_visitante_slug=match.equipo_visitante_slug,
                posicion_local=match.posicion_local,
                posicion_visitante=match.posicion_visitante,
                fecha_hora_inicio=match.fecha_hora_inicio,
                goles_local_final=match.goles_local_final,
                goles_visitante_final=match.goles_visitante_final,
                estado=match.estado,
                origen_datos=match.origen_datos,
                habilitado_promocion=match.habilitado_promocion,
                tipo_fase=phase.tipo_fase,
                tiempo_extra=match.tiempo_extra,
                goles_local_tiempo_extra=match.goles_local_tiempo_extra,
                goles_visitante_tiempo_extra=match.goles_visitante_tiempo_extra,
                penales_local=match.penales_local,
                penales_visitante=match.penales_visitante,
                acertantes_por_negocio={
                    businesses[business_id]: count
                    for business_id, count in exact_winners
                    if business_id in businesses
                },
                codigos_retenidos_por_negocio={
                    businesses[business_id]: count
                    for business_id, count in held_codes
                    if business_id in businesses
                },
            )
        teams = tuple(sorted((match.equipo_local_slug, match.equipo_visitante_slug)))
        grouped.setdefault((phase.id, teams[0], teams[1]), []).append(response)

    phase_order = {
        phase.id: (phase.orden, phase.nombre.casefold())
        for phase in session.scalars(
            select(FaseTorneo).where(FaseTorneo.torneo == tournament_name)
        )
        if is_liguilla_phase(phase)
    }

    def series_order(item: tuple[tuple[UUID, str, str], list[PartidoAdminResponse]]):
        (phase_id, team_a, team_b), legs = item
        positions = [
            position
            for leg in legs
            for position in (leg.posicion_local, leg.posicion_visitante)
            if position is not None
        ]
        seeds = sorted(set(positions))
        first_kickoff = min(leg.fecha_hora_inicio for leg in legs)
        return (
            phase_order.get(phase_id, (99, "")),
            seeds[0] if seeds else 99,
            seeds[1] if len(seeds) > 1 else 99,
            first_kickoff,
            team_a.casefold(),
            team_b.casefold(),
        )

    result: list[PartidoAdminResponse] = []
    for (_, legs) in sorted(grouped.items(), key=series_order):
        result.extend(
            sorted(
                legs,
                key=lambda leg: (
                    0 if leg.juego_serie == "IDA" else 1,
                    leg.fecha_hora_inicio,
                    str(leg.partido_id),
                ),
            )
        )
    return result


@router.patch("/partidos/{partido_id}/habilitar", response_model=PartidoAdminResponse)
def habilitar_partido(
    partido_id: UUID,
    payload: HabilitarPartidoRequest,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> PartidoAdminResponse:
    match = _match_in_scope(session, partido_id, torneo_id, tipo_fase)
    match.habilitado_promocion = payload.habilitado_promocion
    session.commit()
    return next(
        item
        for item in listar_partidos_admin(
            torneo_id=torneo_id or match.fase_id,
            tipo_fase=tipo_fase,
            _={"rol": "ADMINISTRADOR"},
            session=session,
        )
        if item.partido_id == match.id
    )


@router.post(
    "/partidos/manual",
    response_model=PartidoAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
def crear_partido_manual(
    payload: PartidoManualRequest,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> PartidoAdminResponse:
    phase = (
        session.get(FaseTorneo, payload.fase_id)
        if payload.fase_id
        else get_active_liguilla_phase(session)
    )
    if phase is None or not is_liguilla_phase(phase):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No hay una fase activa de Liguilla para el partido.",
        )
    home = payload.equipo_local_slug.strip()
    away = payload.equipo_visitante_slug.strip()
    if not home or not away or home.casefold() == away.casefold():
        raise HTTPException(status_code=422, detail="Los equipos deben ser distintos.")
    match = Partido(
        fase_id=phase.id,
        juego_serie=payload.juego_serie,
        equipo_local_slug=home,
        equipo_visitante_slug=away,
        posicion_local=payload.posicion_local,
        posicion_visitante=payload.posicion_visitante,
        fecha_hora_inicio=as_mexico_city(payload.fecha_hora_inicio),
        origen_datos="MANUAL",
    )
    session.add(match)
    match.habilitado_promocion = payload.habilitado_promocion
    session.commit()
    session.refresh(match)
    return PartidoAdminResponse(
        partido_id=match.id,
        fase_id=phase.id,
        fase_nombre=phase.nombre,
        juego_serie=match.juego_serie,
        equipo_local_slug=match.equipo_local_slug,
        equipo_visitante_slug=match.equipo_visitante_slug,
        posicion_local=match.posicion_local,
        posicion_visitante=match.posicion_visitante,
        fecha_hora_inicio=match.fecha_hora_inicio,
        goles_local_final=None,
        goles_visitante_final=None,
        estado=match.estado,
        origen_datos=match.origen_datos,
        habilitado_promocion=match.habilitado_promocion,
        acertantes_por_negocio={},
        codigos_retenidos_por_negocio={},
        tipo_fase=phase.tipo_fase,
    )


@router.put("/partidos/{partido_id}", response_model=PartidoAdminResponse)
@router.patch("/partidos/{partido_id}", response_model=PartidoAdminResponse)
def editar_partido(
    partido_id: UUID,
    payload: PartidoAdminUpdateRequest,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> PartidoAdminResponse:
    match = _match_in_scope(session, partido_id, torneo_id, tipo_fase)
    if match.estado == "CERRADO_ENVIADO":
        raise HTTPException(status_code=409, detail="El resultado enviado es inmutable.")
    if match.estado not in {"PROGRAMADO", "FINALIZADO_RETENIDO"}:
        raise HTTPException(status_code=409, detail="Este partido ya no se puede editar.")
    changes = payload.model_dump(exclude_unset=True)
    if "fase_id" in changes and changes["fase_id"] is not None:
        phase = session.get(FaseTorneo, changes["fase_id"])
        if phase is None or not is_liguilla_phase(phase):
            raise HTTPException(status_code=422, detail="La ronda seleccionada no es válida.")
        current_phase = session.get(FaseTorneo, match.fase_id)
        if current_phase is None or phase.torneo != current_phase.torneo:
            raise HTTPException(status_code=422, detail="El partido debe permanecer en el mismo torneo.")
        if tipo_fase is not None and phase.tipo_fase != tipo_fase:
            raise HTTPException(status_code=422, detail="El partido debe permanecer en la ronda seleccionada.")
        match.fase_id = phase.id
    for field in ("equipo_local_slug", "equipo_visitante_slug"):
        if field in changes and changes[field] is not None:
            changes[field] = changes[field].strip()
            if not changes[field]:
                raise HTTPException(status_code=422, detail="Los equipos son obligatorios.")
    for field, value in changes.items():
        if field == "fase_id":
            continue
        if field in {"equipo_local_slug", "equipo_visitante_slug", "fecha_hora_inicio", "juego_serie"} and value is None:
            continue
        setattr(
            match,
            field,
            as_mexico_city(value)
            if field == "fecha_hora_inicio" and value is not None
            else value,
        )
    if match.equipo_local_slug.casefold() == match.equipo_visitante_slug.casefold():
        raise HTTPException(status_code=422, detail="Los equipos deben ser distintos.")
    if match.posicion_local is not None and match.posicion_local == match.posicion_visitante:
        raise HTTPException(status_code=422, detail="Los equipos deben tener posiciones distintas.")
    if match.estado == "FINALIZADO_RETENIDO":
        match.estado = "PROGRAMADO"
        match.goles_local_final = None
        match.goles_visitante_final = None
        match.tiempo_extra = None
        match.goles_local_tiempo_extra = None
        match.goles_visitante_tiempo_extra = None
        match.penales_local = None
        match.penales_visitante = None
        session.execute(delete(CodigoRecompensa).where(
            CodigoRecompensa.partido_id == match.id,
            CodigoRecompensa.estado == "RETENIDO",
        ))
        session.execute(update(Pronostico).where(Pronostico.partido_id == match.id).values(acertado=None))
    session.commit()
    current_phase = session.get(FaseTorneo, match.fase_id)
    return next(item for item in listar_partidos_admin(
        torneo_id=torneo_id or match.fase_id,
        tipo_fase=tipo_fase or (current_phase.tipo_fase if current_phase else None),
        _={"rol": "ADMINISTRADOR"},
        session=session,
    ) if item.partido_id == match.id)


@router.delete(
    "/partidos/{partido_id}",
    response_model=EliminarPartidoResponse,
)
def eliminar_partido(
    partido_id: UUID,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> EliminarPartidoResponse:
    match = _match_in_scope(session, partido_id, torneo_id, tipo_fase)
    match = session.scalar(
        select(Partido).where(Partido.id == match.id).with_for_update()
    )
    assert match is not None
    if match.estado == "CERRADO_ENVIADO":
        raise HTTPException(status_code=409, detail="El partido enviado no se puede eliminar.")
    if match.estado not in {"PROGRAMADO", "FINALIZADO_RETENIDO"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este partido no se puede eliminar.",
        )

    match_codes = select(CodigoRecompensa.id).where(
        CodigoRecompensa.partido_id == match.id
    )
    preserved_codes = session.scalar(
        select(func.count(CodigoRecompensa.id)).where(
            CodigoRecompensa.partido_id == match.id,
            CodigoRecompensa.estado != "RETENIDO",
        )
    ) or 0
    session.execute(
        update(CodigoRecompensa)
        .where(
            CodigoRecompensa.partido_id == match.id,
            CodigoRecompensa.estado != "RETENIDO",
        )
        .values(partido_id=None)
    )
    session.execute(
        delete(CodigoRecompensa).where(
            CodigoRecompensa.id.in_(match_codes),
            CodigoRecompensa.estado == "RETENIDO",
        )
    )
    session.execute(
        delete(Pronostico).where(Pronostico.partido_id == match.id)
    )
    session.delete(match)
    session.commit()
    return EliminarPartidoResponse(
        partido_id=partido_id,
        eliminado=True,
        codigos_preservados=preserved_codes,
    )


@router.delete(
    "/liguilla/fases/{fase_id}",
    response_model=EliminarFaseLiguillaResponse,
)
def eliminar_torneo_liguilla(
    fase_id: UUID,
    incluir_activa: bool = Query(
        default=False,
        description=(
            "Confirmación explícita para eliminar también la Liguilla activa; "
            "el sistema queda sin ronda activa, listo para crear o activar otra."
        ),
    ),
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> EliminarFaseLiguillaResponse:
    phase = session.get(FaseTorneo, fase_id)
    if phase is None or not is_liguilla_phase(phase):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fase de Liguilla no encontrada.",
        )

    tournament_phases = [
        item
        for item in session.scalars(
            select(FaseTorneo)
            .where(FaseTorneo.torneo == phase.torneo)
            .with_for_update()
        )
        if is_liguilla_phase(item)
    ]
    was_active = any(item.activa for item in tournament_phases)
    if was_active and not incluir_activa:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "No se puede eliminar un torneo con una fase activa sin "
                "confirmar «Eliminar Liguilla activa»."
            ),
        )
    tournament = phase.torneo
    summary = delete_tournament(session, tournament)
    session.commit()
    return EliminarFaseLiguillaResponse(
        torneo=tournament,
        fases_eliminadas=len(tournament_phases),
        partidos_eliminados=summary.partidos,
        pronosticos_eliminados=summary.pronosticos,
        codigos_eliminados=summary.codigos,
        era_activa=was_active,
    )


@router.delete(
    "/liguilla/torneos/{torneo_id}",
    response_model=EliminarFaseLiguillaResponse,
)
def eliminar_torneo_por_id(
    torneo_id: UUID,
    incluir_activa: bool = Query(default=False),
    claims: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> EliminarFaseLiguillaResponse:
    return eliminar_torneo_liguilla(torneo_id, incluir_activa, claims, session)


def _validate_final_tiebreak(
    session: Session, match: Partido, payload: PartidoResultadoRequest
) -> None:
    """RN-22: tiempo extra y penales solo en la Vuelta de la Final empatada.

    El empate se calcula con el marcador regular de Ida + Vuelta (el que se
    está capturando); si el tiempo extra rompe el empate no hay penales.
    """
    if not (payload.has_extra_time or payload.has_penalties):
        return
    phase = session.get(FaseTorneo, match.fase_id)
    if phase is None or phase.tipo_fase != "FINAL" or match.juego_serie != "VUELTA":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El tiempo extra y los penales solo aplican a la Vuelta de la Final.",
        )
    # La Ida es el otro partido de la serie (mismos clubes, en cualquier
    # orientación): así funciona igual en modo manual, controlado o API.
    teams = {match.equipo_local_slug, match.equipo_visitante_slug}
    first_leg = next(
        (
            other
            for other in session.scalars(
                select(Partido).where(
                    Partido.fase_id == match.fase_id,
                    Partido.juego_serie == "IDA",
                    Partido.id != match.id,
                )
            )
            if {other.equipo_local_slug, other.equipo_visitante_slug} == teams
        ),
        None,
    )
    if (
        first_leg is None
        or first_leg.goles_local_final is None
        or first_leg.goles_visitante_final is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Captura primero el resultado de la Ida de la Final.",
        )

    def first_leg_goals(slug: str) -> int:
        return (
            first_leg.goles_local_final
            if first_leg.equipo_local_slug == slug
            else first_leg.goles_visitante_final
        )

    home_total = payload.goles_local_final + first_leg_goals(match.equipo_local_slug)
    away_total = payload.goles_visitante_final + first_leg_goals(match.equipo_visitante_slug)
    if home_total != away_total:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El tiempo extra y los penales solo se capturan si el global queda empatado.",
        )
    if payload.has_extra_time:
        home_total += payload.goles_local_tiempo_extra or 0
        away_total += payload.goles_visitante_tiempo_extra or 0
    if payload.has_penalties and home_total != away_total:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="El tiempo extra ya definió al campeón; no hay tanda de penales.",
        )


@router.post("/partidos/{partido_id}/evaluar", response_model=PartidoAdminResponse)
@router.put("/partidos/{partido_id}/resultado", response_model=PartidoAdminResponse)
def guardar_resultado(
    partido_id: UUID,
    payload: PartidoResultadoRequest,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> PartidoAdminResponse:
    match = _match_in_scope(session, partido_id, torneo_id, tipo_fase)
    match = session.scalar(
        select(Partido).where(Partido.id == match.id).with_for_update()
    )
    assert match is not None
    if match.estado == "CERRADO_ENVIADO":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El resultado ya fue enviado y no puede modificarse.",
        )
    _validate_final_tiebreak(session, match, payload)
    match.goles_local_final = payload.goles_local_final
    match.goles_visitante_final = payload.goles_visitante_final
    match.goles_local_tiempo_extra = payload.goles_local_tiempo_extra
    match.goles_visitante_tiempo_extra = payload.goles_visitante_tiempo_extra
    match.penales_local = payload.penales_local
    match.penales_visitante = payload.penales_visitante
    match.tiempo_extra = (
        True if payload.has_extra_time or payload.has_penalties else None
    )
    match.estado = payload.estado
    if payload.estado == "SUSPENDIDO":
        session.execute(
            update(Pronostico)
            .where(Pronostico.partido_id == match.id)
            .values(acertado=False)
        )
    try:
        evaluate_match(session, match)
        if payload.estado == "SUSPENDIDO":
            match.estado = "SUSPENDIDO"
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("No se pudo evaluar el marcador del partido %s", match.id)
        raise
    if payload.estado == "FINALIZADO_RETENIDO":
        try:
            notify_match_participants(session, match, event="RESULTADO_FINAL")
        except Exception:
            logger.exception("Falló la notificación posterior a evaluar el resultado.")
    return next(
        item
        for item in listar_partidos_admin(
            torneo_id=torneo_id or match.fase_id,
            tipo_fase=tipo_fase,
            _={"rol": "ADMINISTRADOR"},
            session=session,
        )
        if item.partido_id == match.id
    )


@router.post(
    "/partidos/{partido_id}/enviar-codigos",
    response_model=EnviarCodigosResponse,
)
def enviar_codigos(
    partido_id: UUID,
    torneo_id: UUID | None = Query(default=None),
    tipo_fase: Annotated[
        str | None, Query(pattern="^(CUARTOS_FINAL|SEMIFINAL|FINAL)$")
    ] = None,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> EnviarCodigosResponse:
    match = _match_in_scope(session, partido_id, torneo_id, tipo_fase)
    match = session.scalar(
        select(Partido).where(Partido.id == match.id).with_for_update()
    )
    assert match is not None
    if match.estado == "CERRADO_ENVIADO":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Los códigos de este partido ya fueron enviados.",
        )
    if match.estado != "FINALIZADO_RETENIDO":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Solo se pueden enviar códigos de un resultado final revisado.",
        )

    sent_at = now_mexico_city()
    codes = session.scalars(
        select(CodigoRecompensa)
        .where(
            CodigoRecompensa.partido_id == match.id,
            CodigoRecompensa.estado == "RETENIDO",
        )
        .with_for_update()
    ).all()
    for code in codes:
        code.estado = "VALIDO"
        code.fecha_envio = sent_at
        code.fecha_vencimiento = expiration_at(sent_at)
    match.estado = "CERRADO_ENVIADO"
    session.commit()

    try:
        notify_match_participants(session, match, event="CODIGOS_LIBERADOS")
    except Exception:
        logger.exception("Falló la notificación posterior a liberar códigos.")
    return EnviarCodigosResponse(
        partido_id=match.id,
        codigos_liberados=len(codes),
        estado=match.estado,
    )


@router.get("/estado-api")
def estado_sincronizacion_api(
    _: dict = Depends(require_admin),
) -> dict:
    return get_sync_status()


@router.post("/sincronizar-api")
def sincronizar_api_deportiva(
    payload: SincronizarApiRequest | None = Body(default=None),
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> dict:
    test_mode = bool(
        payload and (payload.modo_prueba or payload.modo_controlado)
    )
    if not test_mode:
        return sync_matches_detailed(session, None, persist=True)

    strategy = payload.estrategia if payload else None
    active_phase = get_active_liguilla_phase(session)
    created = False
    if active_phase is None or strategy == "CREAR_LIGUILLA_PRUEBA":
        tournament = create_test_tournament(session)
        created = True
    else:
        tournament = active_phase.torneo
        conflict = liguilla_conflict(session, tournament)
        if conflict.exists and strategy != "LIMPIAR_LIGUILLA":
            # No se mezcla nada ni se guarda estado: el administrador decide.
            session.rollback()
            return {
                **get_sync_status(),
                "estado": "REQUIERE_CONFIRMACION",
                "detalle": (
                    f"«{tournament}» ya tiene {conflict.partidos_manuales} partido(s) "
                    f"manual(es), {conflict.partidos_automaticos} automático(s) real(es) "
                    f"y {conflict.partidos_controlados_en_uso} simulado(s) con pronósticos "
                    "o códigos. Elige una Liguilla de prueba dedicada o limpia la "
                    "Liguilla activa para no mezclar partidos."
                ),
                "conflicto": conflict.as_dict(),
                "modo_prueba": True,
            }
        if conflict.exists:
            # Confirmación explícita: se vacía la Liguilla (conserva sus rondas).
            clear_tournament_matches(session, tournament)
    records, detail = controlled_quarterfinals(session, tournament)
    if created:
        detail = f"Se creó la Liguilla de prueba dedicada «{tournament}». {detail}"
    elif strategy == "LIMPIAR_LIGUILLA":
        detail = (
            f"Se limpiaron los partidos previos de «{tournament}» por confirmación "
            f"explícita. {detail}"
        )
    return sync_matches_detailed(
        session,
        records,
        persist=True,
        test_mode=True,
        test_detail=detail,
    )


@router.get(
    "/modo-controlado/estado", response_model=EstadoModoControladoResponse
)
def estado_modo_controlado(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> EstadoModoControladoResponse:
    return EstadoModoControladoResponse(**controlled_status(session))


@router.post("/modo-controlado/avanzar")
def avanzar_modo_controlado(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> dict:
    """Genera Semifinal o Final simuladas con los clasificados reales."""
    try:
        _, records, detail = controlled_next_round(session)
    except ControlledModeError as error:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from error
    return sync_matches_detailed(
        session, records, persist=True, test_mode=True, test_detail=detail
    )


@router.post("/pruebas/purgar", response_model=PurgarPruebasResponse)
def purgar_datos_prueba(
    payload: PurgarPruebasRequest,
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> PurgarPruebasResponse:
    """Borra Liguillas de prueba dedicadas y partidos simulados (con canjes)."""
    if not payload.confirmar:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Confirma explícitamente la limpieza de datos de prueba.",
        )
    result = purge_test_data(session)
    session.commit()
    return PurgarPruebasResponse(**result)


@router.post("/sincronizar")
def sincronizar_partidos(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> dict[str, int]:
    result = sync_matches(session)
    return {"partidos_sincronizados": result}


@router.post("/notificaciones/prueba")
def probar_notificaciones_push(
    _: dict = Depends(require_admin),
    session: Session = Depends(get_db),
) -> dict:
    return send_test_notification(session)
