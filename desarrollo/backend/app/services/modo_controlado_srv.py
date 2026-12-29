"""Modo controlado de pruebas: una Liguilla simulada completa y aislada.

* Paso 1 (Cuartos): 8 partidos con 8 clubes reales al azar, cruces oficiales
  1°-8°, 2°-7°, 3°-6° y 4°-5°, Ida en casa del peor sembrado y Vuelta en casa
  del mejor sembrado.
* Paso 2 (Semifinal): cuando los 8 partidos de Cuartos tienen resultado, avanzan
  los 4 clasificados reales (global y, si empata, mejor posición) y se
  reacomodan como 1° vs 4° y 2° vs 3° de los clasificados.
* Paso 3 (Final): los 2 ganadores de Semifinal juegan Ida y Vuelta; si la serie
  empata se resuelve con tiempo extra y penales (RN-22).

Los partidos simulados se identifican por `api_external_id` con el prefijo
`CONTROLLED_EXTERNAL_PREFIX` y siempre tienen origen `AUTOMATICO`. Nunca se
mezclan con partidos `MANUAL` o reales de la API: si la Liguilla activa ya
tiene partidos de otro origen (o partidos simulados con pronósticos o
códigos), el administrador debe elegir una Liguilla de prueba dedicada o
limpiar explícitamente la Liguilla activa.
"""

import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.timezone import as_mexico_city, now_mexico_city
from app.models import CodigoRecompensa, FaseTorneo, Partido, Pronostico
from app.services.partidos_srv import (
    RESOLVED_MATCH_STATES,
    is_liguilla_phase,
    series_outcome,
)


CONTROLLED_EXTERNAL_PREFIX = "__liguilla_modo_controlado__"
CONTROLLED_TOURNAMENT_PREFIX = "Prueba controlada"
RoundType = Literal["CUARTOS_FINAL", "SEMIFINAL", "FINAL"]
Strategy = Literal["CREAR_LIGUILLA_PRUEBA", "LIMPIAR_LIGUILLA"]

ROUNDS: dict[str, tuple[str, int]] = {
    "CUARTOS_FINAL": ("Cuartos de Final", 1),
    "SEMIFINAL": ("Semifinal", 2),
    "FINAL": ("Final", 3),
}
ROUND_ORDER: tuple[RoundType, ...] = ("CUARTOS_FINAL", "SEMIFINAL", "FINAL")
# Series esperadas por ronda; nunca se presentan más en la llave.
SERIES_PER_ROUND = {"CUARTOS_FINAL": 4, "SEMIFINAL": 2, "FINAL": 1}
_QUARTERFINAL_SEEDS = ((1, 8), (2, 7), (3, 6), (4, 5))


class ControlledModeError(Exception):
    """El paso pedido del modo controlado no puede ejecutarse todavía."""


def is_controlled_match(match: Partido) -> bool:
    return bool(
        match.api_external_id
        and match.api_external_id.startswith(CONTROLLED_EXTERNAL_PREFIX)
    )


def round_of(phase: FaseTorneo) -> str | None:
    from app.services.api_deportiva_srv import _round_name

    return _round_name(phase)


def tournament_phases(session: Session, tournament: str) -> dict[str, FaseTorneo]:
    phases: dict[str, FaseTorneo] = {}
    for phase in session.scalars(
        select(FaseTorneo)
        .where(FaseTorneo.torneo == tournament)
        .order_by(FaseTorneo.orden, FaseTorneo.nombre)
    ):
        kind = round_of(phase) if is_liguilla_phase(phase) else None
        if kind is not None and kind not in phases:
            phases[kind] = phase
    return phases


def ensure_round(session: Session, tournament: str, kind: str) -> FaseTorneo:
    phase = tournament_phases(session, tournament).get(kind)
    if phase is None:
        name, order = ROUNDS[kind]
        phase = FaseTorneo(
            nombre=name,
            torneo=tournament,
            orden=order,
            activa=False,
            tipo_fase=kind,
            es_promocional=True,
        )
        session.add(phase)
        session.flush()
    return phase


def activate_round(session: Session, tournament: str, kind: str) -> FaseTorneo:
    phase = ensure_round(session, tournament, kind)
    session.execute(
        update(FaseTorneo).where(FaseTorneo.activa.is_(True)).values(activa=False)
    )
    phase.activa = True
    session.flush()
    return phase


def _tournament_matches(session: Session, tournament: str) -> list[Partido]:
    phase_ids = [phase.id for phase in tournament_phases(session, tournament).values()]
    if not phase_ids:
        return []
    return list(
        session.scalars(
            select(Partido)
            .where(Partido.fase_id.in_(phase_ids))
            .order_by(Partido.fecha_hora_inicio, Partido.id)
        )
    )


def _in_use(session: Session, match_ids: list[Any]) -> set[Any]:
    if not match_ids:
        return set()
    with_predictions = set(
        session.scalars(
            select(Pronostico.partido_id).where(Pronostico.partido_id.in_(match_ids))
        )
    )
    with_codes = set(
        session.scalars(
            select(CodigoRecompensa.partido_id).where(
                CodigoRecompensa.partido_id.in_(match_ids)
            )
        )
    )
    return with_predictions | with_codes


@dataclass
class DeletionSummary:
    partidos: int = 0
    pronosticos: int = 0
    codigos: int = 0


def delete_matches(session: Session, match_ids: list[Any]) -> DeletionSummary:
    """Borra partidos con sus pronósticos y códigos (cualquier estado)."""
    summary = DeletionSummary()
    if not match_ids:
        return summary
    summary.codigos = session.execute(
        delete(CodigoRecompensa).where(CodigoRecompensa.partido_id.in_(match_ids))
    ).rowcount or 0
    summary.pronosticos = session.execute(
        delete(Pronostico).where(Pronostico.partido_id.in_(match_ids))
    ).rowcount or 0
    summary.partidos = session.execute(
        delete(Partido).where(Partido.id.in_(match_ids))
    ).rowcount or 0
    session.flush()
    return summary


def clear_tournament_matches(session: Session, tournament: str) -> DeletionSummary:
    """Vacía una Liguilla (todas sus rondas) sin borrar las rondas."""
    return delete_matches(
        session, [match.id for match in _tournament_matches(session, tournament)]
    )


def delete_tournament(session: Session, tournament: str) -> DeletionSummary:
    """Borra una Liguilla completa: rondas, partidos, pronósticos y códigos."""
    phase_ids = [
        phase.id
        for phase in session.scalars(
            select(FaseTorneo).where(FaseTorneo.torneo == tournament)
        )
        if is_liguilla_phase(phase)
    ]
    match_ids = list(
        session.scalars(select(Partido.id).where(Partido.fase_id.in_(phase_ids)))
    ) if phase_ids else []
    summary = delete_matches(session, match_ids)
    if phase_ids:
        # Códigos conservados sin partido (partidos borrados antes) de la Liguilla.
        summary.codigos += session.execute(
            delete(CodigoRecompensa).where(CodigoRecompensa.fase_id.in_(phase_ids))
        ).rowcount or 0
        session.execute(delete(FaseTorneo).where(FaseTorneo.id.in_(phase_ids)))
    session.flush()
    return summary


@dataclass
class LiguillaConflict:
    torneo: str
    partidos_manuales: int = 0
    partidos_automaticos: int = 0
    partidos_controlados_en_uso: int = 0
    pronosticos: int = 0
    codigos: int = 0

    @property
    def exists(self) -> bool:
        return bool(
            self.partidos_manuales
            or self.partidos_automaticos
            or self.partidos_controlados_en_uso
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "torneo": self.torneo,
            "partidos_manuales": self.partidos_manuales,
            "partidos_automaticos": self.partidos_automaticos,
            "partidos_controlados_en_uso": self.partidos_controlados_en_uso,
            "pronosticos": self.pronosticos,
            "codigos": self.codigos,
        }


def liguilla_conflict(session: Session, tournament: str) -> LiguillaConflict:
    """Partidos que impiden generar una prueba controlada sin mezclar orígenes."""
    matches = _tournament_matches(session, tournament)
    conflict = LiguillaConflict(torneo=tournament)
    controlled_ids = [match.id for match in matches if is_controlled_match(match)]
    used_controlled = _in_use(session, controlled_ids)
    for match in matches:
        if is_controlled_match(match):
            if match.id in used_controlled:
                conflict.partidos_controlados_en_uso += 1
        elif match.origen_datos == "MANUAL":
            conflict.partidos_manuales += 1
        else:
            conflict.partidos_automaticos += 1
    match_ids = [match.id for match in matches]
    if match_ids:
        conflict.pronosticos = session.scalar(
            select(func.count(Pronostico.id)).where(Pronostico.partido_id.in_(match_ids))
        ) or 0
        conflict.codigos = session.scalar(
            select(func.count(CodigoRecompensa.id)).where(
                CodigoRecompensa.partido_id.in_(match_ids)
            )
        ) or 0
    return conflict


def create_test_tournament(session: Session) -> str:
    """Crea una Liguilla de prueba dedicada con nombre único y sus 3 rondas."""
    base = (
        f"{CONTROLLED_TOURNAMENT_PREFIX} "
        f"{now_mexico_city().strftime('%d/%m/%Y %H:%M')}"
    )
    name, suffix = base, 2
    while session.scalar(select(FaseTorneo.id).where(FaseTorneo.torneo == name).limit(1)):
        name, suffix = f"{base} ({suffix})", suffix + 1
    for kind in ROUND_ORDER:
        ensure_round(session, name, kind)
    return name


def _kickoff_base(session: Session, tournament: str, gap_days: int) -> datetime:
    tomorrow = now_mexico_city().replace(
        hour=19, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    latest = max(
        (as_mexico_city(match.fecha_hora_inicio) for match in _tournament_matches(session, tournament)),
        default=None,
    )
    if latest is None:
        return tomorrow
    after_latest = latest.replace(hour=19, minute=0, second=0, microsecond=0) + timedelta(
        days=gap_days
    )
    return max(tomorrow, after_latest)


def _leg_records(
    run_id: str,
    kind: str,
    pairs: list[tuple[tuple[str, int], tuple[str, int]]],
    base: datetime,
) -> list[dict[str, Any]]:
    """Ida en casa del peor sembrado; Vuelta (+3 días) en casa del mejor."""
    records: list[dict[str, Any]] = []
    for index, ((best_slug, best_pos), (worst_slug, worst_pos)) in enumerate(pairs):
        # Calendario escalonado: la primera mitad de los cruces juega un día
        # después que la segunda (como 3°-6°/4°-5° antes que 1°-8°/2°-7°).
        day_offset = 1 if index < len(pairs) // 2 else 0
        slot = timedelta(hours=2, minutes=6) * (index % 2)
        for leg, extra_days, home, away in (
            ("IDA", 0, (worst_slug, worst_pos), (best_slug, best_pos)),
            ("VUELTA", 3, (best_slug, best_pos), (worst_slug, worst_pos)),
        ):
            kickoff = base + timedelta(days=day_offset + extra_days) + slot
            records.append({
                "external_id": (
                    f"{CONTROLLED_EXTERNAL_PREFIX}:{run_id}:{kind}:"
                    f"{best_pos}v{worst_pos}:{leg}"
                ),
                "fase": kind,
                "juego_serie": leg,
                "equipo_local_slug": home[0],
                "equipo_visitante_slug": away[0],
                "posicion_local": home[1],
                "posicion_visitante": away[1],
                "fecha_hora_inicio": kickoff.isoformat(),
                "estado": "PROGRAMADO",
            })
    return records


def controlled_quarterfinals(
    session: Session,
    tournament: str,
    rng: random.Random | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Paso 1: activa Cuartos y prepara 8 partidos con clubes al azar.

    Debe llamarse solo si `liguilla_conflict` no reporta conflictos: borra los
    partidos simulados anteriores de la Liguilla (de todas las rondas), que
    por definición no tienen pronósticos ni códigos.
    """
    from app.services.push_srv import _CLUB_NAMES

    previous = [
        match.id
        for match in _tournament_matches(session, tournament)
        if is_controlled_match(match)
    ]
    removed = delete_matches(session, previous).partidos
    activate_round(session, tournament, "CUARTOS_FINAL")

    rng = rng or random.Random()
    clubs = rng.sample(sorted(_CLUB_NAMES), 8)
    seeded = {seed: slug for seed, slug in enumerate(clubs, start=1)}
    pairs = [
        ((seeded[best], best), (seeded[worst], worst))
        for best, worst in _QUARTERFINAL_SEEDS
    ]
    records = _leg_records(
        uuid.uuid4().hex[:10],
        "CUARTOS_FINAL",
        pairs,
        _kickoff_base(session, tournament, gap_days=2),
    )
    detail = (
        f"Cuartos de Final controlados en «{tournament}»: 4 cruces oficiales "
        f"(1°-8°, 2°-7°, 3°-6°, 4°-5°) con Ida y Vuelta, {len(records)} partidos "
        "guardados con clubes al azar."
    )
    if removed:
        detail += f" Se reemplazaron {removed} partido(s) de una prueba anterior sin pronósticos ni códigos."
    return records, detail


@dataclass
class SeriesState:
    teams: tuple[tuple[str, int | None], tuple[str, int | None]]
    legs: list[Partido] = field(default_factory=list)
    winner: str | None = None
    complete: bool = False


def _series(matches: list[Partido], kind: str) -> list[SeriesState]:
    grouped: dict[tuple[str, str], list[Partido]] = {}
    for match in matches:
        key = tuple(sorted((match.equipo_local_slug, match.equipo_visitante_slug)))
        grouped.setdefault(key, []).append(match)  # type: ignore[arg-type]
    result: list[SeriesState] = []
    for (team_a, team_b), legs in grouped.items():
        def position(slug: str) -> int | None:
            known = [
                leg.posicion_local if leg.equipo_local_slug == slug else leg.posicion_visitante
                for leg in legs
            ]
            known = [value for value in known if value is not None]
            return min(known) if known else None

        teams = ((team_a, position(team_a)), (team_b, position(team_b)))
        ida = next((leg for leg in legs if leg.juego_serie == "IDA"), None)
        vuelta = next((leg for leg in legs if leg.juego_serie == "VUELTA"), None)
        outcome = series_outcome(kind, (ida, vuelta), teams[0], teams[1])
        result.append(
            SeriesState(
                teams=teams,
                legs=legs,
                winner=outcome.winner,
                complete=outcome.complete,
            )
        )
    return result


def _pending_results(matches: list[Partido]) -> int:
    return sum(
        1
        for match in matches
        if match.estado not in RESOLVED_MATCH_STATES
        or match.goles_local_final is None
        or match.goles_visitante_final is None
    )


def controlled_status(session: Session) -> dict[str, Any]:
    """Estado del modo controlado en la Liguilla activa y siguiente paso."""
    from app.services.participacion_srv import get_active_liguilla_phase

    active = get_active_liguilla_phase(session)
    status: dict[str, Any] = {
        "torneo": active.torneo if active else None,
        "ronda_activa": round_of(active) if active else None,
        "es_controlada": False,
        "mezcla_origenes": False,
        "rondas": [],
        "siguiente_paso": "CUARTOS_FINAL",
        "puede_avanzar": False,
        "motivo": None,
        "campeon_slug": None,
    }
    if active is None:
        status["motivo"] = "No hay una Liguilla activa; la prueba creará una Liguilla dedicada."
        return status

    phases = tournament_phases(session, active.torneo)
    matches = _tournament_matches(session, active.torneo)
    controlled = [match for match in matches if is_controlled_match(match)]
    others = [match for match in matches if not is_controlled_match(match)]
    status["es_controlada"] = bool(controlled) and not others
    status["mezcla_origenes"] = bool(controlled) and bool(others)
    by_round: dict[str, list[Partido]] = {kind: [] for kind in ROUND_ORDER}
    phase_round = {phase.id: kind for kind, phase in phases.items()}
    for match in matches:
        kind = phase_round.get(match.fase_id)
        if kind:
            by_round[kind].append(match)
    status["rondas"] = [
        {
            "tipo_fase": kind,
            "partidos": len(by_round[kind]),
            "con_resultado": len(by_round[kind]) - _pending_results(by_round[kind]),
        }
        for kind in ROUND_ORDER
    ]
    if not status["es_controlada"]:
        status["motivo"] = (
            "La Liguilla activa mezcla partidos simulados con partidos manuales o reales."
            if status["mezcla_origenes"]
            else "La Liguilla activa no es una prueba controlada."
        )
        return status

    for previous, kind in (("CUARTOS_FINAL", "SEMIFINAL"), ("SEMIFINAL", "FINAL")):
        if by_round[kind]:
            continue
        status["siguiente_paso"] = kind
        expected = SERIES_PER_ROUND[previous] * 2
        pending = _pending_results(by_round[previous]) + max(
            0, expected - len(by_round[previous])
        )
        series = _series(by_round[previous], previous)
        undecided = sum(1 for item in series if item.winner is None)
        if pending:
            status["motivo"] = (
                f"Faltan {pending} resultado(s) de {ROUNDS[previous][0]} para generar "
                f"{'las Semifinales' if kind == 'SEMIFINAL' else 'la Final'}."
            )
        elif undecided or len(series) != SERIES_PER_ROUND[previous]:
            status["motivo"] = f"Hay series de {ROUNDS[previous][0]} sin clasificado."
        else:
            status["puede_avanzar"] = True
        return status

    status["siguiente_paso"] = None
    final_series = _series(by_round["FINAL"], "FINAL")
    champion = final_series[0].winner if len(final_series) == 1 else None
    status["campeon_slug"] = champion
    status["motivo"] = (
        "La Liguilla controlada ya tiene campeón."
        if champion
        else "Captura la Final (Ida y Vuelta; en empate, tiempo extra y penales)."
    )
    return status


def controlled_next_round(
    session: Session,
) -> tuple[str, list[dict[str, Any]], str]:
    """Pasos 2 y 3: genera Semifinal o Final con los clasificados reales."""
    status = controlled_status(session)
    kind = status["siguiente_paso"]
    if kind not in {"SEMIFINAL", "FINAL"} or not status["puede_avanzar"]:
        raise ControlledModeError(
            status["motivo"] or "No hay una ronda siguiente que generar."
        )
    tournament = status["torneo"]
    previous = "CUARTOS_FINAL" if kind == "SEMIFINAL" else "SEMIFINAL"
    phases = tournament_phases(session, tournament)
    previous_matches = [
        match
        for match in _tournament_matches(session, tournament)
        if match.fase_id == phases[previous].id
    ]
    qualified: list[tuple[str, int]] = []
    for item in _series(previous_matches, previous):
        slug, position = next(team for team in item.teams if team[0] == item.winner)
        qualified.append((slug, position if position is not None else 99))
    # Reacomodo por posición en la tabla: el mejor contra el peor clasificado.
    qualified.sort(key=lambda team: (team[1], team[0]))
    pairs = [
        (qualified[index], qualified[len(qualified) - 1 - index])
        for index in range(len(qualified) // 2)
    ]
    activate_round(session, tournament, kind)
    records = _leg_records(
        uuid.uuid4().hex[:10], kind, pairs, _kickoff_base(session, tournament, gap_days=2)
    )
    pairing = ", ".join(f"{best[1]}° vs {worst[1]}°" for best, worst in pairs)
    label = "Semifinales" if kind == "SEMIFINAL" else "Final"
    detail = (
        f"{label} controladas en «{tournament}»: clasificados reacomodados por "
        f"posición ({pairing}) con Ida y Vuelta, {len(records)} partidos guardados."
    )
    if kind == "FINAL":
        detail += " Si el global empata se define con tiempo extra y penales."
    return kind, records, detail


def purge_test_data(session: Session) -> dict[str, int]:
    """Borra las Liguillas de prueba dedicadas y todo partido simulado."""
    summary = DeletionSummary()
    tournaments = sorted(
        {
            phase.torneo
            for phase in session.scalars(
                select(FaseTorneo).where(
                    FaseTorneo.torneo.startswith(CONTROLLED_TOURNAMENT_PREFIX, autoescape=True)
                )
            )
        }
    )
    for tournament in tournaments:
        removed = delete_tournament(session, tournament)
        summary.partidos += removed.partidos
        summary.pronosticos += removed.pronosticos
        summary.codigos += removed.codigos
    controlled_ids = list(
        session.scalars(
            select(Partido.id).where(
                Partido.api_external_id.startswith(CONTROLLED_EXTERNAL_PREFIX, autoescape=True)
            )
        )
    )
    removed = delete_matches(session, controlled_ids)
    summary.partidos += removed.partidos
    summary.pronosticos += removed.pronosticos
    summary.codigos += removed.codigos
    return {
        "liguillas_eliminadas": len(tournaments),
        "partidos_eliminados": summary.partidos,
        "pronosticos_eliminados": summary.pronosticos,
        "codigos_eliminados": summary.codigos,
    }
