import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UsuarioPersonal(Base):
    __tablename__ = "usuarios_personal"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    negocio_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("negocios.id"), nullable=True
    )
    rol: Mapped[str] = mapped_column(String(20), nullable=False)
    credencial_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    intentos_fallidos: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    bloqueado_hasta: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
