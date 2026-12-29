from app.core.database import Base
from app import models


def test_model_tables_and_documented_constraints_are_registered() -> None:
    assert set(Base.metadata.tables) == {
        "negocios",
        "usuarios_personal",
        "fases_torneo",
        "partidos",
        "participantes_anonimos",
        "pronosticos",
        "codigos_recompensa",
        "suscripciones_push",
    }

    expected_constraints = {
        "partidos": {"ck_partidos_estado", "ck_partidos_penales"},
        "pronosticos": {
            "ck_pronosticos_goles_local",
            "ck_pronosticos_goles_visitante",
            "uq_pronosticos_participante_partido",
        },
        "codigos_recompensa": {
            "ck_codigos_estado",
            "ck_codigos_formato",
            "uq_codigos_negocio_codigo",
            "uq_codigos_un_premio_por_juego_serie",
            "ck_codigos_juego_serie",
            "uq_codigos_evento_canje",
        },
        "participantes_anonimos": {
            "uq_participantes_negocio_browser_token",
        },
        "suscripciones_push": {"uq_suscripciones_participante_endpoint"},
    }

    for table_name, expected_names in expected_constraints.items():
        names = {
            constraint.name
            for constraint in Base.metadata.tables[table_name].constraints
            if constraint.name
        }
        assert expected_names <= names


def test_reward_uniqueness_is_per_round_and_leg() -> None:
    constraint = next(
        item
        for item in Base.metadata.tables["codigos_recompensa"].constraints
        if item.name == "uq_codigos_un_premio_por_juego_serie"
    )
    assert [column.name for column in constraint.columns] == [
        "negocio_id", "fase_id", "participante_id", "juego_serie",
    ]
    assert not Base.metadata.tables["suscripciones_push"].c.endpoint.unique
