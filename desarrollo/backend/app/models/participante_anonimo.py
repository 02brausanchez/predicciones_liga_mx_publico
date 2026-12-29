import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ParticipanteAnonimo(Base):
    __tablename__ = "participantes_anonimos"
    __table_args__ = (
        UniqueConstraint(
            "negocio_id", "browser_token",
            name="uq_participantes_negocio_browser_token",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    negocio_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("negocios.id"), nullable=False
    )
    browser_token: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    acepto_reglas: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
