"""Create the initial Liga MX prediction schema.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "negocios",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("logo_filename", sa.String(length=255), nullable=False),
        sa.Column("hora_inicio_participacion", sa.Time(), nullable=False),
        sa.Column("hora_fin_participacion", sa.Time(), nullable=False),
        sa.Column(
            "habilitado_manual", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("compra_minima", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("descripcion_premio", sa.String(length=255), nullable=False),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "fases_torneo",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nombre", sa.String(length=80), nullable=False),
        sa.Column("torneo", sa.String(length=80), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column(
            "activa", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "participantes_anonimos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("negocio_id", sa.Uuid(), nullable=False),
        sa.Column("browser_token", sa.Uuid(), nullable=False),
        sa.Column(
            "acepto_reglas", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "negocio_id", "browser_token",
            name="uq_participantes_negocio_browser_token",
        ),
    )
    op.create_table(
        "usuarios_personal",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("negocio_id", sa.Uuid(), nullable=True),
        sa.Column("rol", sa.String(length=20), nullable=False),
        sa.Column("credencial_hash", sa.String(length=255), nullable=False),
        sa.Column("intentos_fallidos", sa.Integer(), server_default="0", nullable=False),
        sa.Column("bloqueado_hasta", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "actualizado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "partidos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fase_id", sa.Uuid(), nullable=False),
        sa.Column("api_external_id", sa.String(length=120), nullable=True),
        sa.Column("equipo_local_slug", sa.String(length=80), nullable=False),
        sa.Column("equipo_visitante_slug", sa.String(length=80), nullable=False),
        sa.Column("posicion_local", sa.Integer(), nullable=True),
        sa.Column("posicion_visitante", sa.Integer(), nullable=True),
        sa.Column("fecha_hora_inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("goles_local_final", sa.Integer(), nullable=True),
        sa.Column("goles_visitante_final", sa.Integer(), nullable=True),
        sa.Column("estado", sa.String(length=30), server_default="PROGRAMADO", nullable=False),
        sa.Column("origen_datos", sa.String(length=20), server_default="API", nullable=False),
        sa.Column(
            "habilitado_promocion", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column(
            "actualizado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "estado IN ('PROGRAMADO', 'FINALIZADO_RETENIDO', "
            "'CERRADO_ENVIADO', 'SUSPENDIDO')",
            name="ck_partidos_estado",
        ),
        sa.ForeignKeyConstraint(["fase_id"], ["fases_torneo.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("api_external_id"),
    )
    op.create_table(
        "pronosticos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participante_id", sa.Uuid(), nullable=False),
        sa.Column("partido_id", sa.Uuid(), nullable=False),
        sa.Column("goles_local", sa.Integer(), nullable=False),
        sa.Column("goles_visitante", sa.Integer(), nullable=False),
        sa.Column("acertado", sa.Boolean(), nullable=True),
        sa.Column(
            "visible_en_historial", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "actualizado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "goles_local BETWEEN 0 AND 15", name="ck_pronosticos_goles_local"
        ),
        sa.CheckConstraint(
            "goles_visitante BETWEEN 0 AND 15",
            name="ck_pronosticos_goles_visitante",
        ),
        sa.ForeignKeyConstraint(["participante_id"], ["participantes_anonimos.id"]),
        sa.ForeignKeyConstraint(["partido_id"], ["partidos.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "participante_id", "partido_id",
            name="uq_pronosticos_participante_partido",
        ),
    )
    op.create_table(
        "codigos_recompensa",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("negocio_id", sa.Uuid(), nullable=False),
        sa.Column("fase_id", sa.Uuid(), nullable=False),
        sa.Column("participante_id", sa.Uuid(), nullable=False),
        sa.Column("codigo", sa.String(length=5), nullable=False),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("fecha_envio", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fecha_vencimiento", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fecha_canje", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origen_canje", sa.String(length=20), nullable=True),
        sa.Column("evento_canje_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "estado IN ('RETENIDO', 'VALIDO', 'RECLAMADO', 'VENCIDO')",
            name="ck_codigos_estado",
        ),
        sa.CheckConstraint(
            "codigo ~ '^[A-HJ-NP-Z2-9]{5}$'", name="ck_codigos_formato"
        ),
        sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
        sa.ForeignKeyConstraint(["fase_id"], ["fases_torneo.id"]),
        sa.ForeignKeyConstraint(["participante_id"], ["participantes_anonimos.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "negocio_id", "codigo", name="uq_codigos_negocio_codigo"
        ),
        sa.UniqueConstraint(
            "negocio_id", "fase_id", "participante_id",
            name="uq_codigos_un_premio_por_fase",
        ),
        sa.UniqueConstraint("evento_canje_id", name="uq_codigos_evento_canje"),
    )
    op.create_table(
        "suscripciones_push",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("participante_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.Text(), nullable=False),
        sa.Column("auth", sa.Text(), nullable=False),
        sa.Column(
            "creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["participante_id"], ["participantes_anonimos.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint"),
    )


def downgrade() -> None:
    op.drop_table("suscripciones_push")
    op.drop_table("codigos_recompensa")
    op.drop_table("pronosticos")
    op.drop_table("partidos")
    op.drop_table("usuarios_personal")
    op.drop_table("participantes_anonimos")
    op.drop_table("fases_torneo")
    op.drop_table("negocios")
