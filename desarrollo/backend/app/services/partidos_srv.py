import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal


LIGUILLA_PHASE_NAMES = frozenset(
    {
        "cuartos de final",
        "eliminatoria",
        "fase eliminatoria",
        "final",
        "liguilla",
        "octavos de final",
        "play-in",
        "repechaje",
        "semifinal",
    }
)


def is_liguilla_phase(phase: object) -> bool:
    if getattr(phase, "es_promocional", False):
        return True
    if getattr(phase, "tipo_fase", None) in {
        "CUARTOS_FINAL",
        "SEMIFINAL",
        "FINAL",
    }:
        return True
    name = getattr(phase, "nombre", "")
    normalized = unicodedata.normalize("NFKD", name)
    normalized = "".join(
        character for character in normalized
        if not unicodedata.combining(character)
    )
    return " ".join(normalized.casefold().split()) in LIGUILLA_PHASE_NAMES


# --- Series de Ida y Vuelta (RN-21, RN-22) ------------------------------

RESOLVED_MATCH_STATES = frozenset({"FINALIZADO_RETENIDO", "CERRADO_ENVIADO"})
DecidedBy = Literal["GLOBAL", "POSICION", "TIEMPO_EXTRA", "PENALES"]


@dataclass
class SeriesOutcome:
    """Resultado de una serie a partir de sus partidos.

    `global_goals` incluye los goles del tiempo extra (como en el marcador
    oficial de la serie); `regular_goals` solo los 90 minutos. Los penales
    nunca se suman a ningún marcador: solo definen al ganador de la Final.
    """

    regular_goals: dict[str, int] = field(default_factory=dict)
    global_goals: dict[str, int] = field(default_factory=dict)
    penalties: dict[str, int] | None = None
    has_result: bool = False
    complete: bool = False
    winner: str | None = None
    decided_by: DecidedBy | None = None


def _side(leg: Any, slug: str, local_attr: str, visitor_attr: str) -> Any:
    return getattr(leg, local_attr) if leg.equipo_local_slug == slug else getattr(leg, visitor_attr)


def series_outcome(
    tipo_fase: str | None,
    legs: Iterable[Any | None],
    team_a: tuple[str, int | None],
    team_b: tuple[str, int | None],
) -> SeriesOutcome:
    """Determina quién avanza en una serie según el reglamento de Liguilla.

    * Gana el global de los 90 minutos de Ida y Vuelta.
    * Cuartos y Semifinal: si empata, avanza el club mejor ubicado en la tabla.
    * Final: la tabla no desempata; se juega tiempo extra y, si persiste el
      empate, tanda de penales.
    """
    present = [leg for leg in legs if leg is not None]
    (slug_a, position_a), (slug_b, position_b) = team_a, team_b
    outcome = SeriesOutcome(
        regular_goals={slug_a: 0, slug_b: 0},
        global_goals={slug_a: 0, slug_b: 0},
    )
    penalties: dict[str, int] = {}
    for leg in present:
        if leg.goles_local_final is None or leg.goles_visitante_final is None:
            continue
        outcome.has_result = True
        for slug in (slug_a, slug_b):
            regular = _side(leg, slug, "goles_local_final", "goles_visitante_final")
            extra = _side(
                leg, slug, "goles_local_tiempo_extra", "goles_visitante_tiempo_extra"
            )
            outcome.regular_goals[slug] += regular
            outcome.global_goals[slug] += regular + (extra or 0)
            shootout = _side(leg, slug, "penales_local", "penales_visitante")
            if shootout is not None:
                penalties[slug] = shootout
    if len(penalties) == 2:
        outcome.penalties = penalties

    outcome.complete = len(present) == 2 and all(
        leg.goles_local_final is not None
        and leg.goles_visitante_final is not None
        and leg.estado in RESOLVED_MATCH_STATES
        for leg in present
    )
    if not outcome.complete:
        return outcome

    regular_a, regular_b = outcome.regular_goals[slug_a], outcome.regular_goals[slug_b]
    if regular_a != regular_b:
        outcome.winner = slug_a if regular_a > regular_b else slug_b
        outcome.decided_by = "GLOBAL"
        return outcome
    if tipo_fase == "FINAL":
        total_a, total_b = outcome.global_goals[slug_a], outcome.global_goals[slug_b]
        if total_a != total_b:
            outcome.winner = slug_a if total_a > total_b else slug_b
            outcome.decided_by = "TIEMPO_EXTRA"
        elif outcome.penalties and penalties[slug_a] != penalties[slug_b]:
            outcome.winner = slug_a if penalties[slug_a] > penalties[slug_b] else slug_b
            outcome.decided_by = "PENALES"
        return outcome
    if (
        tipo_fase in {"CUARTOS_FINAL", "SEMIFINAL"}
        and position_a is not None
        and position_b is not None
        and position_a != position_b
    ):
        outcome.winner = slug_a if position_a < position_b else slug_b
        outcome.decided_by = "POSICION"
    return outcome
