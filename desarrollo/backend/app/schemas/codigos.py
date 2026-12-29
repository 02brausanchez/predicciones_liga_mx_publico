from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


CodeStatus = Literal["VALIDO", "RECLAMADO", "VENCIDO", "NO_VALIDO"]


class ValidarCodigoRequest(BaseModel):
    codigo: str = Field(min_length=1, max_length=80)


class CodigoResponse(BaseModel):
    codigo: str
    estado: CodeStatus
    descripcion_premio: str
    compra_minima: Decimal
    fecha_vencimiento: datetime | None = None
    fecha_reclamo: datetime | None = None
    ronda: str | None = None
    tipo_fase: str | None = None
    partido: str | None = None
    equipo_local_slug: str | None = None
    equipo_visitante_slug: str | None = None
    juego_serie: str | None = None
    fecha_partido: datetime | None = None
    partido_id: UUID | None = None
    fase_id: UUID | None = None


class GanadorCodigosResponse(BaseModel):
    participante_id: UUID
    codigos: list[CodigoResponse]


class CanjeResponse(BaseModel):
    codigo: str
    estado: Literal["RECLAMADO"]
    fecha_reclamo: datetime


class CanjeOfflineEvent(BaseModel):
    evento_canje_id: UUID
    codigo: str = Field(min_length=1, max_length=80)
    fecha_local: datetime
    negocio_slug: str = Field(min_length=1, max_length=80)


class SincronizarOfflineRequest(BaseModel):
    eventos: list[CanjeOfflineEvent] = Field(max_length=100)


class ResultadoOfflineResponse(BaseModel):
    evento_canje_id: UUID
    codigo: str
    resultado: Literal["CONFIRMADO", "CONFLICTO"]
    estado_codigo: CodeStatus
    fecha_reclamo: datetime | None = None
    idempotente: bool = False


class SincronizarOfflineResponse(BaseModel):
    resultados: list[ResultadoOfflineResponse]
