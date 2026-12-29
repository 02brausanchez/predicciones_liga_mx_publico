from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class EstadoNegocioResponse(BaseModel):
    negocio_slug: str
    nombre: str
    logo_filename: str
    hora_inicio_participacion: time
    hora_fin_participacion: time
    compra_minima: Decimal
    descripcion_premio: str
    habilitado_manual: bool
    abierto: bool
    acepto_reglas: bool


class AceptarReglasResponse(BaseModel):
    participante_id: UUID
    acepto_reglas: bool


class MarcadorPronostico(BaseModel):
    goles_local: Annotated[StrictInt, Field(ge=0, le=15)]
    goles_visitante: Annotated[StrictInt, Field(ge=0, le=15)]


class GuardarPronosticoResponse(MarcadorPronostico):
    pronostico_id: UUID
    partido_id: UUID
    actualizado_en: datetime


class PronosticoPartidoResponse(MarcadorPronostico):
    pronostico_id: UUID


class PartidoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    partido_id: UUID
    fase_id: UUID
    tipo_fase: str | None
    fase_nombre: str
    juego_serie: str
    equipo_local_slug: str
    equipo_visitante_slug: str
    posicion_local: int | None
    posicion_visitante: int | None
    fecha_hora_inicio: datetime
    fecha_cierre_pronosticos: datetime
    segundos_para_cierre: int
    estado: str
    habilitado_promocion: bool
    pronostico_actual: PronosticoPartidoResponse | None


class PartidoBracketResponse(BaseModel):
    partido_id: UUID
    fase_id: UUID
    fase_nombre: str
    tipo_fase: str | None
    orden_fase: int
    juego_serie: str
    equipo_local_slug: str
    equipo_visitante_slug: str
    posicion_local: int | None
    posicion_visitante: int | None
    fecha_hora_inicio: datetime
    goles_local_final: int | None
    goles_visitante_final: int | None
    estado: str
    tiempo_extra: bool | None = None
    goles_local_tiempo_extra: int | None = None
    goles_visitante_tiempo_extra: int | None = None
    penales_local: int | None = None
    penales_visitante: int | None = None


class BracketLiguillaResponse(BaseModel):
    torneo: str | None
    partidos: list[PartidoBracketResponse]
    enfrentamientos: list[EnfrentamientoLiguillaResponse] = Field(default_factory=list)
    campeon_slug: str | None = None


class MarcadorGlobalResponse(BaseModel):
    equipo_a_slug: str
    equipo_b_slug: str
    goles_equipo_a: int | None
    goles_equipo_b: int | None


class EnfrentamientoLiguillaResponse(BaseModel):
    fase_id: UUID
    tipo_fase: str | None
    fase_nombre: str
    orden_fase: int
    equipo_a_slug: str
    equipo_b_slug: str
    ida: PartidoBracketResponse | None
    vuelta: PartidoBracketResponse | None
    marcador_global: MarcadorGlobalResponse
    posicion_equipo_a: int | None = None
    posicion_equipo_b: int | None = None
    clasificado_slug: str | None = None
    # Desempate de la Final (RN-22): penales por club, sin sumarse al global.
    penales_equipo_a: int | None = None
    penales_equipo_b: int | None = None
    definido_por: Literal["GLOBAL", "POSICION", "TIEMPO_EXTRA", "PENALES"] | None = None


class HistorialItemResponse(BaseModel):
    pronostico_id: UUID
    partido_id: UUID
    tipo_fase: str | None
    fase_nombre: str
    juego_serie: str
    equipo_local_slug: str
    equipo_visitante_slug: str
    goles_local: int
    goles_visitante: int
    goles_local_final: int | None
    goles_visitante_final: int | None
    acertado: bool | None
    estado_partido: str
    fecha_hora_inicio: datetime


class HistorialResponse(BaseModel):
    pronosticos: list[HistorialItemResponse]


class OcultarHistorialResponse(BaseModel):
    pronosticos_ocultos: int


class RecompensaPublicaResponse(BaseModel):
    codigo: str
    estado_codigo: str
    fecha_vencimiento: datetime | None
    partido_id: UUID | None
    fase_id: UUID
    tipo_fase: str | None
    ronda: str
    fecha: datetime | None
    equipo_local_slug: str | None
    equipo_visitante_slug: str | None
    partido: str


class AciertoRetenidoResponse(BaseModel):
    equipo_local_slug: str
    equipo_visitante_slug: str
    ronda: str
    partido_id: UUID


class RecompensaRondaResponse(BaseModel):
    """Estado del código de una (ronda, juego de serie) del participante (RN-13).

    `codigo` solo se expone cuando el código está vigente (VALIDO y dentro de
    los 7 días); los retenidos, reclamados o vencidos nunca revelan su texto.
    """

    fase_id: UUID
    tipo_fase: str | None
    ronda: str
    orden_fase: int
    estado_codigo: Literal["RETENIDO", "VALIDO", "RECLAMADO", "VENCIDO"]
    codigo: str | None
    fecha_vencimiento: datetime | None
    fecha_reclamo: datetime | None
    partido_id: UUID | None
    partido: str
    equipo_local_slug: str | None
    equipo_visitante_slug: str | None
    juego_serie: str | None
    fecha: datetime | None


class RecompensasResponse(BaseModel):
    negocio_slug: str
    compra_minima: Decimal
    descripcion_premio: str
    codigo: str | None
    estado_codigo: str | None
    fecha_vencimiento: datetime | None
    recompensas: list[RecompensaPublicaResponse] = Field(default_factory=list)
    acierto_retenido: AciertoRetenidoResponse | None = None
    rondas: list[RecompensaRondaResponse] = Field(default_factory=list)
