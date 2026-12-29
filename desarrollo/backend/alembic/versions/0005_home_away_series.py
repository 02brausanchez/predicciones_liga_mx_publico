"""Add home and away leg marker to Liguilla matches.

Revision ID: 0005_home_away_series
Revises: 0004_promotional_liguilla_phase
Create Date: 2026-12-03
"""
from alembic import op
import sqlalchemy as sa
import uuid


revision = "0005_home_away_series"
down_revision = "0004_promotional_liguilla_phase"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "partidos",
        sa.Column("juego_serie", sa.String(length=10), server_default="IDA", nullable=False),
    )
    op.create_check_constraint(
        "ck_partidos_juego_serie", "partidos", "juego_serie IN ('IDA', 'VUELTA')"
    )
    _complete_existing_tournaments()


def _complete_existing_tournaments() -> None:
    bind = op.get_bind()
    phases = sa.table(
        "fases_torneo",
        sa.column("id", sa.Uuid()),
        sa.column("nombre", sa.String()),
        sa.column("torneo", sa.String()),
        sa.column("orden", sa.Integer()),
        sa.column("activa", sa.Boolean()),
        sa.column("tipo_fase", sa.String()),
        sa.column("es_promocional", sa.Boolean()),
    )
    round_names = {
        "CUARTOS_FINAL": ("Cuartos de Final", 1),
        "SEMIFINAL": ("Semifinal", 2),
        "FINAL": ("Final", 3),
    }
    existing = bind.execute(sa.select(phases)).mappings().all()
    tournaments: set[str] = set()
    present: dict[str, set[str]] = {}
    for phase in existing:
        tipo = phase["tipo_fase"]
        name = (phase["nombre"] or "").casefold()
        if tipo is None:
            tipo = next(
                (key for key, (label, _) in round_names.items()
                 if name == label.casefold() or name.endswith(" - " + label.casefold())),
                None,
            )
            if tipo:
                bind.execute(
                    phases.update().where(phases.c.id == phase["id"]).values(
                        tipo_fase=tipo, orden=round_names[tipo][1], es_promocional=True
                    )
                )
        if phase["es_promocional"] or tipo in round_names:
            tournaments.add(phase["torneo"])
            if tipo in round_names:
                present.setdefault(phase["torneo"], set()).add(tipo)

    for tournament in tournaments:
        for tipo, (name, order) in round_names.items():
            if tipo in present.get(tournament, set()):
                continue
            bind.execute(
                phases.insert().values(
                    id=uuid.uuid4(),
                    nombre=name,
                    torneo=tournament,
                    orden=order,
                    activa=False,
                    tipo_fase=tipo,
                    es_promocional=True,
                )
            )


def downgrade() -> None:
    op.drop_constraint("ck_partidos_juego_serie", "partidos", type_="check")
    op.drop_column("partidos", "juego_serie")
