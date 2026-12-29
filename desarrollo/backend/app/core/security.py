import re
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from passlib.context import CryptContext

from app.core.config import get_settings


PIN_PATTERN = re.compile(r"^[0-9]{4}$")
MASTER_PASSWORD_PATTERN = re.compile(
    r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d@$!%*#?&]{8,}$"
)
password_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def validate_pin(pin: str) -> str:
    if not PIN_PATTERN.fullmatch(pin):
        raise ValueError("El PIN debe contener exactamente cuatro dígitos.")
    return pin


def validate_master_password(password: str) -> str:
    if not MASTER_PASSWORD_PATTERN.fullmatch(password):
        raise ValueError(
            "La contraseña debe tener al menos 8 caracteres, una letra y un "
            "número, y usar únicamente los caracteres permitidos."
        )
    return password


def hash_pin(pin: str) -> str:
    return password_context.hash(validate_pin(pin))


def verify_pin(pin: str, hashed_pin: str) -> bool:
    if not PIN_PATTERN.fullmatch(pin):
        return False
    return password_context.verify(pin, hashed_pin)


def hash_master_password(password: str) -> str:
    return password_context.hash(validate_master_password(password))


def verify_master_password(password: str, password_hash: str) -> bool:
    if not MASTER_PASSWORD_PATTERN.fullmatch(password):
        return False
    return password_context.verify(password, password_hash)


def create_access_token(
    claims: dict[str, Any],
    expires_delta: timedelta | None = None,
) -> str:
    settings = get_settings()
    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY debe configurarse antes de crear tokens.")
    expiry = datetime.now(timezone.utc) + (
        expires_delta
        or timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload = {**claims, "exp": expiry}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY debe configurarse antes de validar tokens.")
    return jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"])


def issue_staff_access_token(user_id: str, role: str, business_id: str | None) -> str:
    return create_access_token(
        {
            "sub": user_id,
            "rol": role,
            "negocio_id": business_id,
        }
    )
