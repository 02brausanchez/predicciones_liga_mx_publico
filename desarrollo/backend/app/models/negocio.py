import uuid
from datetime import datetime, time
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Numeric, String, Time, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Negocio(Base):
    __tablename__ = "negocios"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    nombre: Mapped[str] = mapped_column(String(120), nullable=False)
    logo_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    hora_inicio_participacion: Mapped[time] = mapped_column(Time, nullable=False)
    hora_fin_participacion: Mapped[time] = mapped_column(Time, nullable=False)
    habilitado_manual: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    compra_minima: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False
    )
    descripcion_premio: Mapped[str] = mapped_column(String(255), nullable=False)
    creado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
