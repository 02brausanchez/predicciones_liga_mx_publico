"""Mark rounds that are explicitly activated for the promotion.

Revision ID: 0004_promotional_liguilla_phase
Revises: 0003_offline_redemption_audit
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa


revision = "0004_promotional_liguilla_phase"
down_revision = "0003_offline_redemption_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "fases_torneo",
        sa.Column("tipo_fase", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "fases_torneo",
        sa.Column(
            "es_promocional",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_fases_tipo_fase",
        "fases_torneo",
        "tipo_fase IS NULL OR tipo_fase IN "
        "('CUARTOS_FINAL', 'SEMIFINAL', 'FINAL')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_fases_tipo_fase",
        "fases_torneo",
        type_="check",
    )
    op.drop_column("fases_torneo", "es_promocional")
    op.drop_column("fases_torneo", "tipo_fase")
