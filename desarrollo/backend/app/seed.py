from datetime import time
from decimal import Decimal
from typing import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_master_password, hash_pin
from app.models import Negocio, UsuarioPersonal


BUSINESSES = (
    {
        "slug": "los-peques",
        "nombre": "Los Peques",
        "logo_filename": "los-peques.png",
        "hora_inicio_participacion": time(11, 0),
        "hora_fin_participacion": time(19, 0),
        "compra_minima": Decimal("50.00"),
        "descripcion_premio": "2 paletas",
    },
    {
        "slug": "el-nuevo-milenio",
        "nombre": "El Nuevo Milenio",
        "logo_filename": "el-nuevo-milenio.png",
        "hora_inicio_participacion": time(18, 0),
        "hora_fin_participacion": time(0, 0),
        "compra_minima": Decimal("60.00"),
        "descripcion_premio": "1 orden de tacos o 1 torta (a elección)",
    },
)


def seed() -> None:
    settings = get_settings()
    required = {
        "INITIAL_ADMIN_PASSWORD": settings.initial_admin_password,
        "INITIAL_PIN_LOS_PEQUES": settings.initial_pin_los_peques,
        "INITIAL_PIN_NUEVO_MILENIO": settings.initial_pin_nuevo_milenio,
        "JWT_SECRET_KEY": settings.jwt_secret_key,
    }
    missing = [key for key, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            "Faltan variables requeridas para seed: " + ", ".join(missing)
        )

    admin_password = settings.initial_admin_password
    los_peques_pin = settings.initial_pin_los_peques
    nuevo_milenio_pin = settings.initial_pin_nuevo_milenio
    if admin_password is None or los_peques_pin is None or nuevo_milenio_pin is None:
        raise RuntimeError("Las credenciales iniciales deben configurarse en .env.")

    with SessionLocal.begin() as session:
        businesses: dict[str, Negocio] = {}
        for business_data in BUSINESSES:
            business = session.scalar(
                select(Negocio).where(Negocio.slug == business_data["slug"])
            )
            if business is None:
                business = Negocio(**business_data)
                session.add(business)
                session.flush()
            businesses[business.slug] = business

        accounts = (
            ("ADMINISTRADOR", None, admin_password, hash_master_password),
            (
                "ENCARGADO",
                businesses["los-peques"].id,
                los_peques_pin,
                hash_pin,
            ),
            (
                "ENCARGADO",
                businesses["el-nuevo-milenio"].id,
                nuevo_milenio_pin,
                hash_pin,
            ),
        )
        for role, business_id, credential, hash_credential in accounts:
            _create_account_if_missing(
                session,
                role,
                business_id,
                credential,
                hash_credential,
            )


def _create_account_if_missing(
    session: Session,
    role: str,
    business_id: UUID | None,
    credential: str,
    hash_credential: Callable[[str], str],
) -> None:
    """Create-only: the .env credential is used solely to bootstrap the account.

    An existing account is never modified, so changes made from the admin panel
    (RF-19), lockout counters and other state survive container restarts.
    """
    account_query = select(UsuarioPersonal).where(
        UsuarioPersonal.rol == role,
        UsuarioPersonal.negocio_id.is_(None)
        if business_id is None
        else UsuarioPersonal.negocio_id == business_id,
    )
    if session.scalar(account_query) is not None:
        return
    session.add(
        UsuarioPersonal(
            rol=role,
            negocio_id=business_id,
            credencial_hash=hash_credential(credential),
        )
    )


if __name__ == "__main__":
    seed()
