"""Store the local time attached to an offline redemption event.

Revision ID: 0003_offline_redemption_audit
Revises: 0002_reward_match_link
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = "0003_offline_redemption_audit"
down_revision = "0002_reward_match_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "codigos_recompensa",
        sa.Column("fecha_local", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("codigos_recompensa", "fecha_local")
