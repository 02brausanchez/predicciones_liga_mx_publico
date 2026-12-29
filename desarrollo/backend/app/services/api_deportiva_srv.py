import logging
import threading
import unicodedata
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timezone import as_mexico_city, now_mexico_city
from app.models import FaseTorneo, Partido
from app.services.evaluacion_srv import evaluate_match
from app.services.participacion_srv import get_active_liguilla_phase
from app.services.partidos_srv import is_liguilla_phase


logger = logging.getLogger(__name__)
_status_lock = threading.Lock()
_last_sync: dict[str, Any] | None = None

_ROUND_ALIASES = {
    "CUARTOS_FINAL": "CUARTOS_FINAL",
    "CUARTOS FINAL": "CUARTOS_FINAL",
    "CUARTOS DE FINAL": "CUARTOS_FINAL",
    "QUARTERFINAL": "CUARTOS_FINAL",
    "QUARTER FINAL": "CUARTOS_FINAL",
    "QUARTER-FINAL": "CUARTOS_FINAL",
    "QUARTER FINALS": "CUARTOS_FINAL",
    "QUARTER-FINALS": "CUARTOS_FINAL",
    "QF": "CUARTOS_FINAL",
    "SEMIFINAL": "SEMIFINAL",
    "SEMI FINAL": "SEMIFINAL",
    "SEMI-FINAL": "SEMIFINAL",
    "SEMIFINALES": "SEMIFINAL",
    "SF": "SEMIFINAL",
    "FINAL": "FINAL",
    "F": "FINAL",
}


def fetch_sports_matches() -> list[dict[str, Any]]:
    base_url, api_key = _sports_provider_values()
    if not base_url:
        return []
    if not api_key:
        raise RuntimeError(
            "Falta configurar SPORTS_API_KEY (o API_FOOTBALL_KEY) en .env."
        )
    parsed_url = urlsplit(base_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
        raise RuntimeError(
            "SPORTS_API_BASE_URL (o SPORTS_API_URL) debe ser una URL HTTP o HTTPS válida."
        )
    settings = get_settings()
    league_id = settings.sports_api_league_id or 262
    season = settings.sports_api_season or 2026
    response = httpx.get(
        f"{base_url.rstrip('/')}/fixtures",
        params={"league": league_id, "season": season},
        headers={"x-apisports-key": api_key},
        timeout=10.0,
    )
    response.raise_for_status()
    body = response.json()
    if isinstance(body, dict):
        # API-Football responde HTTP 200 con `errors` (dict o lista) ante una clave
        # inválida, cuota agotada o parámetros erróneos: no es una lista vacía.
        provider_errors = body.get("errors")
        if provider_errors:
            raise RuntimeError(
                "API-Football rechazó la consulta: "
                + _provider_error_message(provider_errors, api_key)
            )
        body = body.get("response", body.get("matches", body.get("data", [])))
    if not isinstance(body, list):
        raise ValueError("La API deportiva debe entregar una lista de partidos.")
    normalized = []
    for item in body:
        if not isinstance(item, dict) or "fixture" not in item:
            normalized.append(item)
            continue
        fixture = item.get("fixture") or {}
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        league = item.get("league") or {}
        def team_slug(team: dict[str, Any]) -> str | None:
            name = str(team.get("name") or "").strip()
            normalized_name = unicodedata.normalize("NFKD", name)
            normalized_name = "".join(c for c in normalized_name if not unicodedata.combining(c)).casefold()
            aliases = {
                "america": "club-america", "club america": "club-america",
                "guadalajara": "cd-guadalajara", "chivas": "cd-guadalajara",
                "leon": "club-leon", "tijuana": "club-tijuana",
                "juarez": "fc-juarez", "fc juarez": "fc-juarez",
                "san luis": "atletico-san-luis", "atletico san luis": "atletico-san-luis",
                "pumas": "pumas-unam", "pumas unam": "pumas-unam",
                "queretaro": "queretaro-fc", "tigres": "tigres-uanl",
                "tigres uanl": "tigres-uanl",
            }
            return aliases.get(normalized_name, normalized_name.replace(" ", "-")) or None
        score = item.get("score") or {}
        full_time = score.get("fulltime") or {}
        extra_time = score.get("extratime") or {}
        penalty = score.get("penalty") or {}
        # `goals` de API-Football ya suma el tiempo extra; el marcador que
        # evalúa pronósticos es el de los 90 minutos (`score.fulltime`).
        regular_home = full_time.get("home")
        regular_away = full_time.get("away")
        if regular_home is None or regular_away is None:
            regular_home, regular_away = goals.get("home"), goals.get("away")
        normalized.append({
            "external_id": fixture.get("id"),
            "fase": league.get("round"),
            "equipo_local_slug": team_slug(teams.get("home") or {}),
            "equipo_visitante_slug": team_slug(teams.get("away") or {}),
            "fecha_hora_inicio": fixture.get("date"),
            "estado": ((fixture.get("status") or {}).get("short")),
            "goles_local_final": regular_home,
            "goles_visitante_final": regular_away,
            "goles_local_tiempo_extra": extra_time.get("home"),
            "goles_visitante_tiempo_extra": extra_time.get("away"),
            "penales_local": penalty.get("home"),
            "penales_visitante": penalty.get("away"),
        })
    return normalized


def _value(record: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in record:
            return record[name]
    return None


def _parse_kickoff(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("El partido no incluye fecha y hora de inicio.")
    return as_mexico_city(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _parse_position(value: Any) -> int | None:
    if value is None:
        return None
    try:
        position = int(value)
    except (TypeError, ValueError):
        return None
    return position if 1 <= position <= 20 else None


def _round_key(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize("NFKD", value)
    normalized = "".join(
        character for character in normalized if not unicodedata.combining(character)
    )
    normalized = " ".join(normalized.replace("_", " ").strip().upper().split())
    return _ROUND_ALIASES.get(normalized)


def _round_name(phase: FaseTorneo) -> str | None:
    if phase.tipo_fase in {"CUARTOS_FINAL", "SEMIFINAL", "FINAL"}:
        return phase.tipo_fase
    return _round_key(phase.nombre)


def _provider_error_message(errors: Any, api_key: str, limit: int = 300) -> str:
    """Mensaje legible del proveedor, sin exponer nunca SPORTS_API_KEY."""
    if isinstance(errors, dict):
        parts = [f"{key}: {value}" for key, value in errors.items()]
    elif isinstance(errors, (list, tuple)):
        parts = [str(item) for item in errors]
    else:
        parts = [str(errors)]
    message = "; ".join(parts) or "error sin detalle"
    if api_key:
        message = message.replace(api_key, "***")
    return message[:limit]


def _provider_configuration() -> tuple[str, bool, bool]:
    base_url, api_key = _sports_provider_values()
    has_url = bool(base_url)
    has_key = bool(api_key)
    if not has_url:
        return "FALTA_URL", has_url, has_key
    if not has_key:
        return "FALTA_API_KEY", has_url, has_key
    return "CONFIGURADO", has_url, has_key


def _sports_provider_values() -> tuple[str, str]:
    settings = get_settings()
    base_url = settings.sports_api_base_url or settings.sports_api_url or ""
    api_key = settings.sports_api_key or settings.api_football_key or ""
    return base_url.strip(), api_key.strip()


_FINISHED_STATES = frozenset(
    {"FINALIZADO", "FINISHED", "FT", "COMPLETED", "AET", "PEN", "FT_PEN"}
)


def _non_negative(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 99 else None


def _apply_tiebreak(match: Partido, record: dict[str, Any]) -> None:
    """Guarda tiempo extra y penales del proveedor sin tocar el marcador regular."""
    extra_home = _non_negative(_value(record, "goles_local_tiempo_extra"))
    extra_away = _non_negative(_value(record, "goles_visitante_tiempo_extra"))
    if extra_home is None or extra_away is None:
        extra_home = extra_away = None
    pen_home = _non_negative(_value(record, "penales_local"))
    pen_away = _non_negative(_value(record, "penales_visitante"))
    if pen_home is None or pen_away is None or pen_home == pen_away:
        pen_home = pen_away = None
    match.goles_local_tiempo_extra = extra_home
    match.goles_visitante_tiempo_extra = extra_away
    match.penales_local = pen_home
    match.penales_visitante = pen_away
    match.tiempo_extra = True if extra_home is not None or pen_home is not None else None


def _notify_evaluated(session: Session, match_ids: list[Any]) -> None:
    """Avisa el resultado de cada partido evaluado por la fuente automática.

    Es el mismo aviso que la captura manual: así ninguna ronda (Cuartos,
    Semifinal o Final, Ida o Vuelta) queda sin notificación por haberse
    resuelto vía API.
    """
    from app.services.push_srv import notify_match_participants

    for match_id in match_ids:
        match = session.get(Partido, match_id)
        if match is None or match.estado != "FINALIZADO_RETENIDO":
            continue
        try:
            notify_match_participants(session, match, event="RESULTADO_FINAL")
        except Exception:
            logger.exception("Falló la notificación del partido sincronizado %s.", match_id)


def _publish_status(result: dict[str, Any]) -> None:
    global _last_sync
    with _status_lock:
        _last_sync = result.copy()


def get_sync_status() -> dict[str, Any]:
    provider_state, has_url, has_key = _provider_configuration()
    with _status_lock:
        last = _last_sync.copy() if _last_sync else None
    if last is None:
        status = "SIN_EJECUCIONES"
    else:
        status = last["estado"]
    if provider_state != "CONFIGURADO":
        provider = provider_state
    elif last and last["estado"] == "ERROR":
        provider = "ERROR"
    elif last and last["estado"] in {"EXITO", "EXITO_PRUEBA"}:
        provider = "DISPONIBLE"
    else:
        provider = "CONFIGURADO"
    return {
        "estado": status,
        "proveedor_estado": provider,
        "proveedor_configurado": has_url and has_key,
        "api_key_configurada": has_key,
        "ultima_sincronizacion": last["ultima_sincronizacion"] if last else None,
        "importados": last["importados"] if last else 0,
        "actualizados": last["actualizados"] if last else 0,
        "omitidos": last["omitidos"] if last else 0,
        "procesados": last["procesados"] if last else 0,
        "detalle": last["detalle"] if last else None,
        "bitacora": last["bitacora"] if last else [],
        "modo_prueba": bool(last and last.get("modo_prueba", False)),
    }


def _result(
    *,
    state: str,
    detail: str | None = None,
    imported: int = 0,
    updated: int = 0,
    skipped: int = 0,
    processed: int = 0,
    log: list[str] | None = None,
    test_mode: bool = False,
) -> dict[str, Any]:
    return {
        "estado": state,
        "proveedor_estado": state,
        "proveedor_configurado": _provider_configuration()[0] == "CONFIGURADO",
        "api_key_configurada": _provider_configuration()[2],
        "ultima_sincronizacion": now_mexico_city().isoformat(),
        "importados": imported,
        "actualizados": updated,
        "omitidos": skipped,
        "procesados": processed,
        "detalle": detail,
        "bitacora": log or [],
        "modo_prueba": test_mode,
    }


def sync_matches_detailed(
    session: Session,
    records: list[dict[str, Any]] | None = None,
    *,
    persist: bool = True,
    test_mode: bool = False,
    test_detail: str | None = None,
) -> dict[str, Any]:
    """Importa partidos del torneo activo y deja un resumen consultable por administración."""
    if records is None:
        _, has_url, has_key = _provider_configuration()
        if not has_url:
            result = _result(
                state="FALTA_URL",
                detail=(
                    "Falta configurar SPORTS_API_BASE_URL (o SPORTS_API_URL) en .env."
                ),
            )
            _publish_status(result)
            return result
        if not has_key:
            result = _result(
                state="FALTA_API_KEY",
                detail=(
                    "Falta configurar SPORTS_API_KEY (o API_FOOTBALL_KEY) en .env."
                ),
            )
            _publish_status(result)
            return result
        try:
            sports_matches = fetch_sports_matches()
        except httpx.RequestError as error:
            logger.warning("No se pudo conectar con la API deportiva: %s", error)
            result = _result(
                state="ERROR",
                detail=(
                    "No hay conexión con la API deportiva configurada. Verifica "
                    "SPORTS_API_BASE_URL y la conexión DNS/Internet del backend."
                ),
            )
            _publish_status(result)
            return result
        except httpx.HTTPStatusError as error:
            status_code = error.response.status_code
            logger.warning("La API deportiva respondió HTTP %s.", status_code)
            result = _result(
                state="ERROR",
                detail=(
                    f"La API deportiva respondió HTTP {status_code}. Verifica "
                    "la URL y las credenciales configuradas."
                ),
            )
            _publish_status(result)
            return result
        except (httpx.HTTPError, RuntimeError, ValueError) as error:
            logger.warning("No se pudo sincronizar la API deportiva: %s", error)
            result = _result(state="ERROR", detail=str(error))
            _publish_status(result)
            return result
    else:
        sports_matches = records

    active_phase = get_active_liguilla_phase(session)
    if active_phase is None:
        result = _result(
            state="SIN_LIGUILLA_ACTIVA",
            detail="Activa una ronda de Cuartos, Semifinal o Final antes de sincronizar.",
            test_mode=test_mode,
        )
        _publish_status(result)
        return result

    phases = [
        phase
        for phase in session.scalars(
            select(FaseTorneo).where(FaseTorneo.torneo == active_phase.torneo)
        )
        if is_liguilla_phase(phase) and _round_name(phase) is not None
    ]
    phases_by_round = {_round_name(phase): phase for phase in phases}
    default_phase = phases_by_round.get(_round_name(active_phase))
    if default_phase is None:
        result = _result(
            state="SIN_LIGUILLA_ACTIVA",
            detail="La ronda activa no pertenece a Cuartos, Semifinal o Final.",
            test_mode=test_mode,
        )
        _publish_status(result)
        return result

    imported = updated = skipped = processed = 0
    log: list[str] = []
    evaluated_ids: list[Any] = []
    for record in sports_matches:
        try:
            external_id = str(_value(record, "external_id", "id", "match_id"))
            phase_name = _value(
                record, "fase", "phase", "stage", "competition_stage", "round"
            )
            if isinstance(phase_name, dict):
                phase_name = phase_name.get("name") or phase_name.get("code")
            if phase_name:
                round_key = _round_key(phase_name)
                phase = phases_by_round.get(round_key) if round_key else None
            else:
                phase = default_phase

            home = _value(
                record, "equipo_local_slug", "home_team", "homeTeam", "home"
            )
            away = _value(
                record,
                "equipo_visitante_slug",
                "away_team",
                "awayTeam",
                "away",
            )
            if isinstance(home, dict):
                home = home.get("slug", home.get("shortName", home.get("name")))
            if isinstance(away, dict):
                away = away.get("slug", away.get("shortName", away.get("name")))
            kickoff = _parse_kickoff(
                _value(
                    record,
                    "fecha_hora_inicio",
                    "kickoff",
                    "start_time",
                    "utcDate",
                )
            )
            home_position = _parse_position(
                _value(record, "posicion_local", "home_position", "homePosition")
            )
            away_position = _parse_position(
                _value(
                    record,
                    "posicion_visitante",
                    "away_position",
                    "awayPosition",
                )
            )
            if (
                not external_id
                or external_id == "None"
                or not home
                or not away
                or phase is None
            ):
                skipped += 1
                continue
        except (TypeError, ValueError) as error:
            logger.warning("Se omitió un partido externo inválido: %s", error)
            skipped += 1
            continue

        match = session.scalar(
            select(Partido).where(Partido.api_external_id == external_id)
        )
        if match is not None and (
            match.origen_datos == "MANUAL" or match.estado == "CERRADO_ENVIADO"
        ):
            skipped += 1
            continue

        series = str(_value(record, "juego_serie", "leg", "fixture_leg") or "IDA").upper()
        if series not in {"IDA", "VUELTA"}:
            series = "IDA"
        is_new_match = match is None
        before = None
        if is_new_match:
            match = Partido(
                fase_id=phase.id,
                api_external_id=external_id,
                equipo_local_slug=str(home),
                equipo_visitante_slug=str(away),
                posicion_local=home_position,
                posicion_visitante=away_position,
                fecha_hora_inicio=kickoff,
                juego_serie=series,
                origen_datos="AUTOMATICO",
            )
            session.add(match)
            session.flush()
            imported += 1
            action = "importado"
        else:
            before = (
                match.fase_id,
                match.equipo_local_slug,
                match.equipo_visitante_slug,
                match.posicion_local,
                match.posicion_visitante,
                match.fecha_hora_inicio,
                match.juego_serie,
                match.origen_datos,
                match.estado,
                match.goles_local_final,
                match.goles_visitante_final,
                match.goles_local_tiempo_extra,
                match.goles_visitante_tiempo_extra,
                match.penales_local,
                match.penales_visitante,
            )
            match.fase_id = phase.id
            match.equipo_local_slug = str(home)
            match.equipo_visitante_slug = str(away)
            match.posicion_local = home_position
            match.posicion_visitante = away_position
            match.fecha_hora_inicio = kickoff
            match.juego_serie = series
            match.origen_datos = "AUTOMATICO"

        state = str(_value(record, "estado", "status") or "").upper()
        if state in {"SUSPENDIDO", "SUSPENDED", "POSTPONED"}:
            match.estado = "SUSPENDIDO"
            match.goles_local_final = None
            match.goles_visitante_final = None
            evaluate_match(session, match)
        elif state in _FINISHED_STATES:
            score_home = _value(record, "goles_local_final", "home_score")
            score_away = _value(record, "goles_visitante_final", "away_score")
            if score_home is None or score_away is None:
                score = _value(record, "score")
                full_time = score.get("fullTime") if isinstance(score, dict) else None
                if isinstance(full_time, dict):
                    score_home = full_time.get("home")
                    score_away = full_time.get("away")
            if score_home is None or score_away is None:
                skipped += 1
                continue
            try:
                final_home = int(score_home)
                final_away = int(score_away)
            except (TypeError, ValueError):
                skipped += 1
                logger.warning("Se omitió un marcador externo inválido para %s.", external_id)
                continue
            if not 0 <= final_home <= 99 or not 0 <= final_away <= 99:
                skipped += 1
                logger.warning("Se omitió un marcador externo fuera de rango para %s.", external_id)
                continue
            needs_evaluation = (
                match.estado != "FINALIZADO_RETENIDO"
                or match.goles_local_final != final_home
                or match.goles_visitante_final != final_away
            )
            match.goles_local_final = final_home
            match.goles_visitante_final = final_away
            _apply_tiebreak(match, record)
            if needs_evaluation:
                evaluate_match(session, match)
                evaluated_ids.append(match.id)

        if is_new_match:
            action = "importado"
        else:
            after = (
                match.fase_id,
                match.equipo_local_slug,
                match.equipo_visitante_slug,
                match.posicion_local,
                match.posicion_visitante,
                match.fecha_hora_inicio,
                match.juego_serie,
                match.origen_datos,
                match.estado,
                match.goles_local_final,
                match.goles_visitante_final,
                match.goles_local_tiempo_extra,
                match.goles_visitante_tiempo_extra,
                match.penales_local,
                match.penales_visitante,
            )
            if before != after:
                updated += 1
                action = "actualizado"
            else:
                action = "sin cambios"
        processed += 1
        if len(log) < 10:
            round_label = phase.nombre
            log.append(
                f"{action.capitalize()}: {home} vs {away} · {round_label} · {series}"
            )

    if persist:
        session.commit()
        _notify_evaluated(session, evaluated_ids)
    else:
        session.flush()
    state = "EXITO_PRUEBA" if test_mode else "EXITO"
    detail = test_detail or (
        "Feed local de prueba importado; los partidos automáticos quedaron guardados."
        if test_mode
        else None
    )
    result = _result(
        state=state,
        detail=detail,
        imported=imported,
        updated=updated,
        skipped=skipped,
        processed=processed,
        log=log,
        test_mode=test_mode,
    )
    _publish_status(result)
    return result


def sync_matches(
    session: Session,
    records: list[dict[str, Any]] | None = None,
) -> int:
    """Compatibilidad con tareas existentes: devuelve los partidos procesados."""
    result = sync_matches_detailed(session, records)
    return int(result["procesados"])
