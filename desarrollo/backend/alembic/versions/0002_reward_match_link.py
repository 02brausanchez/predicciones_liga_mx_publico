"""Associate retained reward codes with the match that generated them.

Revision ID: 0002_reward_match_link
Revises: 0001_initial_schema
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = "0002_reward_match_link"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "codigos_recompensa",
        sa.Column("partido_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_codigos_recompensa_partido_id_partidos",
        "codigos_recompensa",
        "partidos",
        ["partido_id"],
        ["id"],
    )
    op.create_index(
        "ix_codigos_recompensa_partido_id",
        "codigos_recompensa",
        ["partido_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_codigos_recompensa_partido_id", table_name="codigos_recompensa")
    op.drop_constraint(
        "fk_codigos_recompensa_partido_id_partidos",
        "codigos_recompensa",
        type_="foreignkey",
    )
    op.drop_column("codigos_recompensa", "partido_id")
