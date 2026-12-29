"""Rewards per leg, Final tiebreak data and per-participant push subscriptions.

* RN-13: hasta 1 código en la Ida y 1 en la Vuelta de cada ronda. Se agrega
  `codigos_recompensa.juego_serie` (backfill desde el partido; IDA si el código
  quedó desvinculado) y la unicidad pasa a incluirlo.
* RN-22: tiempo extra y penales de la Final, sin mezclarlos con el marcador
  regular que evalúa los pronósticos.
* RN-18: la suscripción Web Push deja de ser única por endpoint para que el
  mismo navegador pueda recibir avisos de ambos negocios.

Revision ID: 0006_leg_rewards_final_tiebreak
Revises: 0005_home_away_series
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_leg_rewards_final_tiebreak"
down_revision = "0005_home_away_series"
branch_labels = None
depends_on = None


def _unique_constraint_on(table: str, columns: list[str]) -> str | None:
    inspector = sa.inspect(op.get_bind())
    for constraint in inspector.get_unique_constraints(table):
        if constraint["column_names"] == columns:
            return constraint["name"]
    return None


def upgrade() -> None:
    # --- Códigos por juego de serie -------------------------------------
    op.add_column(
        "codigos_recompensa",
        sa.Column("juego_serie", sa.String(length=10), nullable=True),
    )
    op.execute(
        """
        UPDATE codigos_recompensa AS c
        SET juego_serie = p.juego_serie
        FROM partidos AS p
        WHERE c.partido_id = p.id
        """
    )
    op.execute(
        "UPDATE codigos_recompensa SET juego_serie = 'IDA' WHERE juego_serie IS NULL"
    )
    op.alter_column(
        "codigos_recompensa",
        "juego_serie",
        nullable=False,
        server_default="IDA",
    )
    op.create_check_constraint(
        "ck_codigos_juego_serie",
        "codigos_recompensa",
        "juego_serie IN ('IDA', 'VUELTA')",
    )
    op.drop_constraint(
        "uq_codigos_un_premio_por_fase", "codigos_recompensa", type_="unique"
    )
    op.create_unique_constraint(
        "uq_codigos_un_premio_por_juego_serie",
        "codigos_recompensa",
        ["negocio_id", "fase_id", "participante_id", "juego_serie"],
    )

    # --- Desempate de la Final -----------------------------------------
    op.add_column("partidos", sa.Column("tiempo_extra", sa.Boolean(), nullable=True))
    op.add_column(
        "partidos", sa.Column("goles_local_tiempo_extra", sa.Integer(), nullable=True)
    )
    op.add_column(
        "partidos",
        sa.Column("goles_visitante_tiempo_extra", sa.Integer(), nullable=True),
    )
    op.add_column("partidos", sa.Column("penales_local", sa.Integer(), nullable=True))
    op.add_column(
        "partidos", sa.Column("penales_visitante", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        "ck_partidos_penales",
        "partidos",
        "(penales_local IS NULL AND penales_visitante IS NULL) OR "
        "(penales_local >= 0 AND penales_visitante >= 0 "
        "AND penales_local <> penales_visitante)",
    )

    # --- Suscripciones Push por participante ---------------------------
    endpoint_unique = _unique_constraint_on("suscripciones_push", ["endpoint"])
    if endpoint_unique:
        op.drop_constraint(endpoint_unique, "suscripciones_push", type_="unique")
    op.create_unique_constraint(
        "uq_suscripciones_participante_endpoint",
        "suscripciones_push",
        ["participante_id", "endpoint"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_suscripciones_participante_endpoint", "suscripciones_push", type_="unique"
    )
    # Conserva la suscripción más reciente por endpoint antes de restaurar la
    # unicidad global.
    op.execute(
        """
        DELETE FROM suscripciones_push AS s
        USING suscripciones_push AS newer
        WHERE s.endpoint = newer.endpoint AND s.creado_en < newer.creado_en
        """
    )
    op.create_unique_constraint(
        "suscripciones_push_endpoint_key", "suscripciones_push", ["endpoint"]
    )

    op.drop_constraint("ck_partidos_penales", "partidos", type_="check")
    for column in (
        "penales_visitante",
        "penales_local",
        "goles_visitante_tiempo_extra",
        "goles_local_tiempo_extra",
        "tiempo_extra",
    ):
        op.drop_column("partidos", column)

    # Volver a 1 código por fase exige descartar el segundo código de la ronda.
    op.execute(
        """
        DELETE FROM codigos_recompensa AS c
        USING codigos_recompensa AS first
        WHERE c.negocio_id = first.negocio_id
          AND c.fase_id = first.fase_id
          AND c.participante_id = first.participante_id
          AND c.juego_serie = 'VUELTA' AND first.juego_serie = 'IDA'
        """
    )
    op.drop_constraint(
        "uq_codigos_un_premio_por_juego_serie", "codigos_recompensa", type_="unique"
    )
    op.create_unique_constraint(
        "uq_codigos_un_premio_por_fase",
        "codigos_recompensa",
        ["negocio_id", "fase_id", "participante_id"],
    )
    op.drop_constraint("ck_codigos_juego_serie", "codigos_recompensa", type_="check")
    op.drop_column("codigos_recompensa", "juego_serie")
