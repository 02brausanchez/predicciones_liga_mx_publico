import uuid

from sqlalchemy import Boolean, CheckConstraint, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class FaseTorneo(Base):
    __tablename__ = "fases_torneo"
    __table_args__ = (
        CheckConstraint(
            "tipo_fase IS NULL OR tipo_fase IN "
            "('CUARTOS_FINAL', 'SEMIFINAL', 'FINAL')",
            name="ck_fases_tipo_fase",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    nombre: Mapped[str] = mapped_column(String(80), nullable=False)
    torneo: Mapped[str] = mapped_column(String(80), nullable=False)
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    activa: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    tipo_fase: Mapped[str | None] = mapped_column(String(20), nullable=True)
    es_promocional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
