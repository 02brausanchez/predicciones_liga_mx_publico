from datetime import datetime, time, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from app.core.timezone import MEXICO_CITY, is_within_business_hours
from app.models import ParticipanteAnonimo
from app.schemas.publico import MarcadorPronostico
from app.seed import BUSINESSES
from app.services.participacion_srv import (
    business_operational_status,
    is_business_open,
    is_prediction_open,
    validate_browser_token,
    validate_goals,
)
from app.services.partidos_srv import is_liguilla_phase


@pytest.mark.parametrize(
    ("at", "expected"),
    [(time(11, 0), True), (time(15, 30), True), (time(19, 1), False)],
)
def test_pu01_los_peques_business_window(at: time, expected: bool) -> None:
    current = datetime.combine(datetime(2026, 11, 29), at, tzinfo=MEXICO_CITY)
    assert is_within_business_hours(time(11), time(19), current) is expected


@pytest.mark.parametrize(
    ("at", "expected"),
    [(time(17, 59), False), (time(18, 0), True), (time(23, 59), True)],
)
def test_pu02_el_nuevo_milenio_overnight_window(
    at: time, expected: bool
) -> None:
    current = datetime.combine(datetime(2026, 11, 29), at, tzinfo=MEXICO_CITY)
    assert is_within_business_hours(time(18), time(0), current) is expected


@pytest.mark.parametrize(
    ("seconds_until_kickoff", "expected"),
    [(1801, True), (1800, False), (1799, False)],
)
def test_pu03_prediction_cutoff_is_strictly_more_than_30_minutes(
    seconds_until_kickoff: int, expected: bool
) -> None:
    now = datetime(2026, 11, 29, 12, 0, tzinfo=MEXICO_CITY)
    kickoff = now + timedelta(seconds=seconds_until_kickoff)
    assert is_prediction_open(kickoff, now) is expected


@pytest.mark.parametrize(
    ("local", "visitor", "valid"),
    [(-1, 0, False), (0, 0, True), (15, 15, True), (16, 0, False)],
)
def test_pu04_goals_are_inclusive_in_range_zero_to_fifteen(
    local: int, visitor: int, valid: bool
) -> None:
    if valid:
        validate_goals(local, visitor)
        assert MarcadorPronostico(
            goles_local=local, goles_visitante=visitor
        )
    else:
        with pytest.raises(ValueError):
            validate_goals(local, visitor)
        with pytest.raises(ValueError):
            MarcadorPronostico(goles_local=local, goles_visitante=visitor)


def test_pu10_only_direct_elimination_phases_are_promotional() -> None:
    assert is_liguilla_phase(SimpleNamespace(nombre="Cuartos de Final"))
    assert is_liguilla_phase(SimpleNamespace(nombre="Semifinal"))
    assert is_liguilla_phase(SimpleNamespace(nombre="Liguilla"))
    assert not is_liguilla_phase(SimpleNamespace(nombre="Fase Regular"))


def test_pu11_participant_identity_is_uuid_v4_without_personal_fields() -> None:
    token = uuid4()
    assert validate_browser_token(token) == token
    with pytest.raises(ValueError):
        validate_browser_token(UUID("00000000-0000-0000-0000-000000000001"))
    assert set(ParticipanteAnonimo.__table__.columns.keys()) == {
        "id",
        "negocio_id",
        "browser_token",
        "acepto_reglas",
        "creado_en",
    }


def test_pu12_manual_business_switches_are_independent() -> None:
    at = datetime(2026, 11, 29, 18, 30, tzinfo=MEXICO_CITY)
    for peques_enabled in (False, True):
        for milenio_enabled in (False, True):
            peques = SimpleNamespace(
                habilitado_manual=peques_enabled,
                hora_inicio_participacion=time(11),
                hora_fin_participacion=time(19),
            )
            milenio = SimpleNamespace(
                habilitado_manual=milenio_enabled,
                hora_inicio_participacion=time(18),
                hora_fin_participacion=time(0),
            )
            assert is_business_open(peques, at) is peques_enabled
            assert is_business_open(milenio, at) is milenio_enabled
            assert business_operational_status(peques, at) == (
                "ABIERTO" if peques_enabled else "DESHABILITADO_MANUALMENTE"
            )
            assert business_operational_status(milenio, at) == (
                "ABIERTO" if milenio_enabled else "DESHABILITADO_MANUALMENTE"
            )

    peques = SimpleNamespace(
        habilitado_manual=True,
        hora_inicio_participacion=time(11),
        hora_fin_participacion=time(19),
    )
    after_hours = datetime(2026, 11, 29, 19, 1, tzinfo=MEXICO_CITY)
    assert business_operational_status(peques, after_hours) == "CERRADO"


def test_pu15_seed_has_approved_prize_metadata() -> None:
    by_slug = {business["slug"]: business for business in BUSINESSES}
    assert by_slug["los-peques"]["compra_minima"] == 50
    assert by_slug["los-peques"]["descripcion_premio"] == "2 paletas"
    assert by_slug["el-nuevo-milenio"]["compra_minima"] == 60
    assert "tacos" in by_slug["el-nuevo-milenio"]["descripcion_premio"]
