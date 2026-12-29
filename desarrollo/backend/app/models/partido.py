import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Partido(Base):
    __tablename__ = "partidos"
    __table_args__ = (
        CheckConstraint(
            "estado IN ('PROGRAMADO', 'FINALIZADO_RETENIDO', "
            "'CERRADO_ENVIADO', 'SUSPENDIDO')",
            name="ck_partidos_estado",
        ),
        CheckConstraint("juego_serie IN ('IDA', 'VUELTA')", name="ck_partidos_juego_serie"),
        CheckConstraint(
            "(penales_local IS NULL AND penales_visitante IS NULL) OR "
            "(penales_local >= 0 AND penales_visitante >= 0 "
            "AND penales_local <> penales_visitante)",
            name="ck_partidos_penales",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    fase_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("fases_torneo.id"), nullable=False
    )
    juego_serie: Mapped[str] = mapped_column(
        String(10), nullable=False, default="IDA", server_default="IDA"
    )
    api_external_id: Mapped[str | None] = mapped_column(
        String(120), nullable=True, unique=True
    )
    equipo_local_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    equipo_visitante_slug: Mapped[str] = mapped_column(String(80), nullable=False)
    posicion_local: Mapped[int | None] = mapped_column(Integer, nullable=True)
    posicion_visitante: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fecha_hora_inicio: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    goles_local_final: Mapped[int | None] = mapped_column(Integer, nullable=True)
    goles_visitante_final: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Desempate de la Final (RN-22). Son datos de desempate y nunca se suman al
    # marcador regular `goles_*_final`, que es el único que evalúa pronósticos.
    tiempo_extra: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    goles_local_tiempo_extra: Mapped[int | None] = mapped_column(Integer, nullable=True)
    goles_visitante_tiempo_extra: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    penales_local: Mapped[int | None] = mapped_column(Integer, nullable=True)
    penales_visitante: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estado: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PROGRAMADO", server_default="PROGRAMADO"
    )
    origen_datos: Mapped[str] = mapped_column(
        String(20), nullable=False, default="API", server_default="API"
    )
    habilitado_promocion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
