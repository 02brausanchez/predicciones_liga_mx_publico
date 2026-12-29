import ipaddress
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.security import validate_master_password


class PartidoManualRequest(BaseModel):
    fase_id: UUID | None = None
    equipo_local_slug: str = Field(min_length=1, max_length=80)
    equipo_visitante_slug: str = Field(min_length=1, max_length=80)
    posicion_local: int | None = Field(default=None, ge=1, le=8)
    posicion_visitante: int | None = Field(default=None, ge=1, le=8)
    fecha_hora_inicio: datetime
    juego_serie: Literal["IDA", "VUELTA"] = "IDA"
    habilitado_promocion: bool = False

    @model_validator(mode="after")
    def validate_positions(self) -> "PartidoManualRequest":
        if (
            self.posicion_local is not None
            and self.posicion_local == self.posicion_visitante
        ):
            raise ValueError("Los equipos deben tener posiciones distintas.")
        return self


LiguillaTipoFase = Literal["CUARTOS_FINAL", "SEMIFINAL", "FINAL"]


class ActivarFaseLiguillaRequest(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)
    tipo_fase: LiguillaTipoFase

    @model_validator(mode="after")
    def normalize_name(self) -> "ActivarFaseLiguillaRequest":
        self.nombre = self.nombre.strip()
        if not self.nombre:
            raise ValueError("El nombre de la fase es obligatorio.")
        return self


class FaseLiguillaResponse(BaseModel):
    fase_id: UUID
    nombre: str
    torneo: str
    orden: int
    tipo_fase: LiguillaTipoFase | None
    es_promocional: bool
    activa: bool


class FaseLiguillaAdminResponse(FaseLiguillaResponse):
    cantidad_partidos: int


class CrearTorneoLiguillaRequest(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def normalize_name(self) -> "CrearTorneoLiguillaRequest":
        self.nombre = self.nombre.strip()
        if not self.nombre:
            raise ValueError("El nombre de la Liguilla es obligatorio.")
        return self


class TorneoLiguillaResponse(BaseModel):
    torneo_id: UUID
    nombre: str
    ronda_activa: LiguillaTipoFase | None
    fases: list[FaseLiguillaAdminResponse]


class ResumenRondaLiguillaResponse(FaseLiguillaAdminResponse):
    partidos_programados: int
    partidos_finalizados: int
    pronosticos: int
    recompensas: int


class ResumenTorneoLiguillaResponse(BaseModel):
    torneo_id: UUID
    nombre: str
    rondas: list[ResumenRondaLiguillaResponse]


class EliminarFaseLiguillaResponse(BaseModel):
    torneo: str
    fases_eliminadas: int
    partidos_eliminados: int
    pronosticos_eliminados: int = 0
    codigos_eliminados: int = 0
    era_activa: bool = False


class EliminarPartidoResponse(BaseModel):
    partido_id: UUID
    eliminado: bool
    codigos_preservados: int


class PartidoResultadoRequest(BaseModel):
    estado: str = "FINALIZADO_RETENIDO"
    # Marcador regular (90 minutos): es el que evalúa los pronósticos.
    goles_local_final: int | None = Field(default=None, ge=0, le=99)
    goles_visitante_final: int | None = Field(default=None, ge=0, le=99)
    # Desempate de la Final (RN-22): solo en la Vuelta con global empatado.
    goles_local_tiempo_extra: int | None = Field(default=None, ge=0, le=99)
    goles_visitante_tiempo_extra: int | None = Field(default=None, ge=0, le=99)
    penales_local: int | None = Field(default=None, ge=0, le=99)
    penales_visitante: int | None = Field(default=None, ge=0, le=99)

    @model_validator(mode="after")
    def validate_result(self) -> "PartidoResultadoRequest":
        if self.estado == "SUSPENDIDO":
            if (
                self.goles_local_final is not None
                or self.goles_visitante_final is not None
                or self.has_extra_time
                or self.has_penalties
            ):
                raise ValueError("Un partido suspendido no puede incluir marcador.")
        elif self.estado == "FINALIZADO_RETENIDO":
            if self.goles_local_final is None or self.goles_visitante_final is None:
                raise ValueError("Se requiere el marcador final de ambos equipos.")
        else:
            raise ValueError("El estado debe ser FINALIZADO_RETENIDO o SUSPENDIDO.")
        if (self.goles_local_tiempo_extra is None) != (
            self.goles_visitante_tiempo_extra is None
        ):
            raise ValueError("Captura los goles del tiempo extra de ambos equipos.")
        if (self.penales_local is None) != (self.penales_visitante is None):
            raise ValueError("Captura los penales de ambos equipos.")
        if self.has_penalties and self.penales_local == self.penales_visitante:
            raise ValueError("Los penales deben definir un ganador (marcadores distintos).")
        return self

    @property
    def has_extra_time(self) -> bool:
        return self.goles_local_tiempo_extra is not None

    @property
    def has_penalties(self) -> bool:
        return self.penales_local is not None


class HabilitarPartidoRequest(BaseModel):
    habilitado_promocion: bool


class DisponibilidadNegocioRequest(BaseModel):
    habilitado_manual: bool


class DisponibilidadNegocioResponse(BaseModel):
    negocio_slug: str
    nombre: str
    habilitado_manual: bool
    estado_operativo: Literal[
        "ABIERTO", "CERRADO", "DESHABILITADO_MANUALMENTE"
    ]


class CredencialesUpdateRequest(BaseModel):
    pin_los_peques: str | None = Field(
        default=None, min_length=4, max_length=4, pattern=r"^[0-9]{4}$"
    )
    pin_el_nuevo_milenio: str | None = Field(
        default=None, min_length=4, max_length=4, pattern=r"^[0-9]{4}$"
    )
    # SEC-09: bcrypt solo considera 72 bytes; la contraseña maestra es ASCII.
    contrasena_actual_admin: str | None = Field(
        default=None, min_length=1, max_length=72
    )
    contrasena_nueva_admin: str | None = Field(
        default=None,
        min_length=8,
        max_length=72,
    )

    @model_validator(mode="after")
    def validate_changes(self) -> "CredencialesUpdateRequest":
        if self.contrasena_actual_admin and not self.contrasena_nueva_admin:
            raise ValueError("Se requiere la nueva contraseña del administrador.")
        if self.contrasena_nueva_admin and not self.contrasena_actual_admin:
            raise ValueError("Se requiere la contraseña actual del administrador.")
        if self.contrasena_nueva_admin:
            validate_master_password(self.contrasena_nueva_admin)
        if not any(
            (
                self.pin_los_peques,
                self.pin_el_nuevo_milenio,
                self.contrasena_nueva_admin,
            )
        ):
            raise ValueError("Debes indicar al menos una credencial por actualizar.")
        return self


class PartidoAdminResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    partido_id: UUID
    fase_id: UUID
    fase_nombre: str
    juego_serie: Literal["IDA", "VUELTA"]
    equipo_local_slug: str
    equipo_visitante_slug: str
    posicion_local: int | None
    posicion_visitante: int | None
    fecha_hora_inicio: datetime
    goles_local_final: int | None
    goles_visitante_final: int | None
    estado: str
    origen_datos: str
    habilitado_promocion: bool
    acertantes_por_negocio: dict[str, int]
    codigos_retenidos_por_negocio: dict[str, int]
    tipo_fase: str | None = None
    tiempo_extra: bool | None = None
    goles_local_tiempo_extra: int | None = None
    goles_visitante_tiempo_extra: int | None = None
    penales_local: int | None = None
    penales_visitante: int | None = None


class PartidoAdminUpdateRequest(BaseModel):
    fase_id: UUID | None = None
    equipo_local_slug: str | None = Field(default=None, min_length=1, max_length=80)
    equipo_visitante_slug: str | None = Field(default=None, min_length=1, max_length=80)
    posicion_local: int | None = Field(default=None, ge=1, le=8)
    posicion_visitante: int | None = Field(default=None, ge=1, le=8)
    fecha_hora_inicio: datetime | None = None
    juego_serie: Literal["IDA", "VUELTA"] | None = None

    @model_validator(mode="after")
    def validate_update(self) -> "PartidoAdminUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Debes indicar al menos un campo por modificar.")
        return self


class EnviarCodigosResponse(BaseModel):
    partido_id: UUID
    codigos_liberados: int
    estado: str


class SincronizarApiRequest(BaseModel):
    modo_prueba: bool = False
    modo_controlado: bool = False
    # Solo se usa cuando la Liguilla activa ya tiene partidos de otro origen:
    # el modo controlado nunca mezcla partidos simulados con manuales o reales.
    estrategia: Literal["CREAR_LIGUILLA_PRUEBA", "LIMPIAR_LIGUILLA"] | None = None


class RondaModoControladoResponse(BaseModel):
    tipo_fase: Literal["CUARTOS_FINAL", "SEMIFINAL", "FINAL"]
    partidos: int
    con_resultado: int


class EstadoModoControladoResponse(BaseModel):
    torneo: str | None
    ronda_activa: str | None
    es_controlada: bool
    mezcla_origenes: bool
    rondas: list[RondaModoControladoResponse]
    siguiente_paso: Literal["CUARTOS_FINAL", "SEMIFINAL", "FINAL"] | None
    puede_avanzar: bool
    motivo: str | None
    campeon_slug: str | None


class PurgarPruebasRequest(BaseModel):
    confirmar: bool = False


class PurgarPruebasResponse(BaseModel):
    liguillas_eliminadas: int
    partidos_eliminados: int
    pronosticos_eliminados: int
    codigos_eliminados: int


# SEC-02: el backend solo envía avisos a los servicios push de los navegadores.
# Se aceptan subdominios de estos dominios (FCM/Chrome, Mozilla, Apple, Windows).
ALLOWED_PUSH_DOMAINS = (
    "googleapis.com",
    "mozilla.com",
    "push.apple.com",
    "notify.windows.com",
    "mozaws.net",
)
MAX_PUSH_KEY_LENGTH = 256


def validate_push_endpoint(value: str) -> str:
    """Rechaza endpoints que harían al backend llamar a hosts arbitrarios (SSRF)."""
    error = ValueError("El endpoint de la suscripción push no está permitido.")
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError as exc:
        raise error from exc
    host = (parts.hostname or "").rstrip(".").lower()
    if (
        parts.scheme != "https"
        or not host
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise error
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise error  # IP literal (interna, loopback o metadata de la nube)
    if not any(host.endswith(f".{domain}") for domain in ALLOWED_PUSH_DOMAINS):
        raise error
    return value.strip()


class SuscripcionPushRequest(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)
    keys: dict[str, str]

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        return validate_push_endpoint(value)

    @model_validator(mode="after")
    def validate_keys(self) -> "SuscripcionPushRequest":
        if not self.keys.get("p256dh") or not self.keys.get("auth"):
            raise ValueError("La suscripción requiere las llaves p256dh y auth.")
        if any(
            len(self.keys[name]) > MAX_PUSH_KEY_LENGTH for name in ("p256dh", "auth")
        ):
            raise ValueError("Las llaves de la suscripción push son demasiado largas.")
        return self
