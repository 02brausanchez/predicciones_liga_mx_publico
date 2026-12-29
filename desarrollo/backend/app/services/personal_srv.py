import logging
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rate_limit import (
    LoginBlock,
    LoginRateLimiter,
    login_rate_limiter,
    staff_account_key,
)
from app.core.security import (
    issue_staff_access_token,
    verify_master_password,
    verify_pin,
)
from app.core.timezone import now_mexico_city
from app.models import Negocio, UsuarioPersonal
from app.schemas.personal import LoginRequest


# Eventos de seguridad del personal. Nunca se registra la IP del origen (RN-03).
security_logger = logging.getLogger("app.security")

# Red de seguridad ante fuerza bruta distribuida (muchos orígenes distintos):
# el limitador en memoria frena cada origen a los 5 fallos; el bloqueo global
# de la cuenta en BD solo se activa con muchos más fallos acumulados, para que
# un único atacante no pueda dejar fuera al encargado real (SEC-03).
MAX_FAILED_ATTEMPTS = 30
LOCKOUT_DURATION = timedelta(minutes=15)


def _raise_blocked(block: LoginBlock, account: str) -> None:
    if block.scope == "ORIGEN":
        security_logger.warning(
            "login_origen_limitado cuenta=%s reintento_en=%ss", account, block.retry_after
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos fallidos desde este dispositivo. Intenta más tarde.",
            headers={"Retry-After": str(block.retry_after)},
        )
    security_logger.warning(
        "login_bloqueo_temporal cuenta=%s reintento_en=%ss", account, block.retry_after
    )
    raise HTTPException(
        status_code=status.HTTP_423_LOCKED,
        detail="Cuenta bloqueada temporalmente por intentos fallidos.",
        headers={"Retry-After": str(block.retry_after)},
    )


def _register_failure(limiter: LoginRateLimiter, origin: str, account: str) -> None:
    security_logger.warning("login_fallido cuenta=%s", account)
    block = limiter.register_failure(origin, account)
    if block is not None:
        security_logger.warning(
            "login_backoff_activado cuenta=%s alcance=%s duracion=%ss",
            account,
            block.scope,
            block.retry_after,
        )


def authenticate_staff(
    session: Session,
    credentials: LoginRequest,
    client_origin: str = "desconocido",
    *,
    limiter: LoginRateLimiter = login_rate_limiter,
) -> tuple[str, UUID | None, str]:
    account_key = staff_account_key(credentials.rol, credentials.negocio_slug)
    block = limiter.check(client_origin, account_key)
    if block is not None:
        _raise_blocked(block, account_key)

    if credentials.rol == "ADMINISTRADOR":
        query = select(UsuarioPersonal).where(
            UsuarioPersonal.rol == "ADMINISTRADOR",
            UsuarioPersonal.negocio_id.is_(None),
        )
        business_id = None
    else:
        business = session.scalar(
            select(Negocio).where(Negocio.slug == credentials.negocio_slug)
        )
        if business is None:
            _register_failure(limiter, client_origin, account_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Credenciales incorrectas.",
            )
        business_id = business.id
        query = select(UsuarioPersonal).where(
            UsuarioPersonal.rol == "ENCARGADO",
            UsuarioPersonal.negocio_id == business_id,
        )

    user = session.scalar(query.with_for_update())
    if user is None:
        _register_failure(limiter, client_origin, account_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas.",
        )

    now = now_mexico_city()
    blocked_until = user.bloqueado_hasta
    if blocked_until is not None and blocked_until.tzinfo is None:
        blocked_until = blocked_until.replace(tzinfo=now.tzinfo)
    if blocked_until is not None and blocked_until > now:
        security_logger.warning("login_cuenta_bloqueada_global cuenta=%s", account_key)
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Cuenta bloqueada temporalmente por intentos fallidos.",
        )
    if user.bloqueado_hasta is not None:
        user.bloqueado_hasta = None
        user.intentos_fallidos = 0

    if credentials.rol == "ADMINISTRADOR":
        valid = verify_master_password(
            credentials.password or "",
            user.credencial_hash,
        )
    else:
        valid = verify_pin(credentials.pin or "", user.credencial_hash)

    if not valid:
        user.intentos_fallidos += 1
        if user.intentos_fallidos >= MAX_FAILED_ATTEMPTS:
            user.bloqueado_hasta = now + LOCKOUT_DURATION
            security_logger.error(
                "login_bloqueo_global_activado cuenta=%s intentos=%s",
                account_key,
                user.intentos_fallidos,
            )
        session.commit()
        _register_failure(limiter, client_origin, account_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas.",
        )

    user.intentos_fallidos = 0
    user.bloqueado_hasta = None
    session.commit()
    limiter.register_success(client_origin, account_key)
    security_logger.info("login_exitoso cuenta=%s", account_key)
    token = issue_staff_access_token(
        str(user.id),
        user.rol,
        str(business_id) if business_id is not None else None,
    )
    return token, business_id, user.rol
