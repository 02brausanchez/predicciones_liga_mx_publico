from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


MAX_PASSWORD_LENGTH = 72


class LoginRequest(BaseModel):
    rol: Literal["ENCARGADO", "ADMINISTRADOR"]
    negocio_slug: str | None = Field(default=None, max_length=80)
    # SEC-09: límites de tamaño. El PIN tiene 4 dígitos (un valor de 4 caracteres
    # no numérico se rechaza como credencial incorrecta y cuenta como intento);
    # bcrypt solo considera 72 bytes y la contraseña maestra es ASCII.
    pin: str | None = Field(default=None, max_length=4)
    password: str | None = Field(default=None, max_length=MAX_PASSWORD_LENGTH)

    @model_validator(mode="after")
    def require_role_credentials(self) -> "LoginRequest":
        if self.rol == "ENCARGADO":
            if not self.negocio_slug or self.pin is None:
                raise ValueError("El encargado requiere negocio_slug y PIN.")
        elif self.password is None:
            raise ValueError("El administrador requiere contraseña.")
        return self


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    rol: Literal["ENCARGADO", "ADMINISTRADOR"]
    negocio_id: UUID | None


class ContextoPersonalResponse(BaseModel):
    """Liguilla activa vista por el personal; `torneo_id` cambia al crear,
    activar o borrar una Liguilla y sirve para vaciar la caché local."""

    torneo_id: UUID | None = None
    torneo: str | None = None
    fase_activa_id: UUID | None = None
    ronda_activa: Literal["CUARTOS_FINAL", "SEMIFINAL", "FINAL"] | None = None
