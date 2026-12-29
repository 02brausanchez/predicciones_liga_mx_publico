import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class SuscripcionPush(Base):
    __tablename__ = "suscripciones_push"
    # Un mismo navegador (endpoint) puede participar en ambos negocios: la
    # suscripción es por participante (negocio + navegador), no global, y no
    # depende de torneo, ronda ni partido.
    __table_args__ = (
        UniqueConstraint(
            "participante_id", "endpoint",
            name="uq_suscripciones_participante_endpoint",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    participante_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("participantes_anonimos.id"), nullable=False
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
