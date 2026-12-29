import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Uuid,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm import synonym

from app.core.database import Base


class CodigoRecompensa(Base):
    __tablename__ = "codigos_recompensa"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('RETENIDO', 'VALIDO', 'RECLAMADO', 'VENCIDO')",
            name="ck_codigos_estado",
        ),
        CheckConstraint(
            "codigo ~ '^[A-HJ-NP-Z2-9]{5}$'", name="ck_codigos_formato"
        ),
        UniqueConstraint(
            "negocio_id", "codigo", name="uq_codigos_negocio_codigo"
        ),
        # RN-13: máximo un código por participante en la Ida y otro en la
        # Vuelta de cada ronda (2 por ronda, 6 en toda la Liguilla).
        UniqueConstraint(
            "negocio_id", "fase_id", "participante_id", "juego_serie",
            name="uq_codigos_un_premio_por_juego_serie",
        ),
        CheckConstraint(
            "juego_serie IN ('IDA', 'VUELTA')", name="ck_codigos_juego_serie"
        ),
        UniqueConstraint("evento_canje_id", name="uq_codigos_evento_canje"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    negocio_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("negocios.id"), nullable=False
    )
    fase_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("fases_torneo.id"), nullable=False
    )
    partido_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("partidos.id"), nullable=True, index=True
    )
    participante_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("participantes_anonimos.id"), nullable=False
    )
    juego_serie: Mapped[str] = mapped_column(
        String(10), nullable=False, default="IDA", server_default="IDA"
    )
    codigo: Mapped[str] = mapped_column(String(5), nullable=False)
    estado: Mapped[str] = mapped_column(String(20), nullable=False)
    fecha_envio: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fecha_vencimiento: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fecha_canje: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fecha_local: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fecha_reclamo = synonym("fecha_canje")
    origen_canje: Mapped[str | None] = mapped_column(String(20), nullable=True)
    evento_canje_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, nullable=True
    )
