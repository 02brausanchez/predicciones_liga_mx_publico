import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Pronostico(Base):
    __tablename__ = "pronosticos"
    __table_args__ = (
        CheckConstraint(
            "goles_local BETWEEN 0 AND 15", name="ck_pronosticos_goles_local"
        ),
        CheckConstraint(
            "goles_visitante BETWEEN 0 AND 15",
            name="ck_pronosticos_goles_visitante",
        ),
        UniqueConstraint(
            "participante_id", "partido_id",
            name="uq_pronosticos_participante_partido",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    participante_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("participantes_anonimos.id"), nullable=False
    )
    partido_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("partidos.id"), nullable=False
    )
    goles_local: Mapped[int] = mapped_column(Integer, nullable=False)
    goles_visitante: Mapped[int] = mapped_column(Integer, nullable=False)
    acertado: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    visible_en_historial: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
