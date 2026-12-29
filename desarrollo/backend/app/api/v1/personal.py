import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models import CodigoRecompensa
from app.schemas.codigos import (
    CanjeResponse,
    CodigoResponse,
    GanadorCodigosResponse,
    SincronizarOfflineRequest,
    SincronizarOfflineResponse,
    ValidarCodigoRequest,
)
from app.schemas.personal import (
    ContextoPersonalResponse,
    LoginRequest,
    LoginResponse,
)
from app.services.codigos_srv import (
    active_tournament_context,
    get_staff_business,
    list_released_codes,
    redeem_reward_code,
    sync_offline_redemptions,
    validate_reward_code,
)
from app.services.personal_srv import authenticate_staff


router = APIRouter(prefix="/personal", tags=["personal"])


def authenticated_claims(
    authorization: str | None = Header(default=None),
) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere autenticación.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_access_token(authorization[7:])
    except (jwt.InvalidTokenError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


@router.post("/login", response_model=LoginResponse)
def login(
    credentials: LoginRequest,
    request: Request,
    session: Session = Depends(get_db),
) -> LoginResponse:
    # Detrás de Caddy, Uvicorn (--proxy-headers con FORWARDED_ALLOW_IPS) entrega
    # aquí la IP real del cliente. Solo se usa como clave en memoria (SEC-03).
    client_origin = request.client.host if request.client else "desconocido"
    token, business_id, role = authenticate_staff(session, credentials, client_origin)
    return LoginResponse(
        access_token=token,
        rol=role,
        negocio_id=business_id,
    )


@router.get("/contexto", response_model=ContextoPersonalResponse)
def contexto_personal(
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> ContextoPersonalResponse:
    """Liguilla y ronda activas: el encargado vacía su caché local al cambiar."""
    get_staff_business(session, claims)
    return ContextoPersonalResponse(**active_tournament_context(session))


@router.get("/codigos", response_model=list[GanadorCodigosResponse])
def listar_codigos(
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> list[GanadorCodigosResponse]:
    business = get_staff_business(session, claims)
    return list_released_codes(session, business)


@router.get("/codigos/offline", response_model=list[GanadorCodigosResponse])
def listar_codigos_offline(
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> list[GanadorCodigosResponse]:
    business = get_staff_business(session, claims)
    return list_released_codes(session, business, include_codes=True)


@router.post("/codigos/validar", response_model=CodigoResponse)
def validar_codigo(
    payload: ValidarCodigoRequest,
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> CodigoResponse:
    business = get_staff_business(session, claims)
    return validate_reward_code(session, business, payload.codigo)


@router.post(
    "/codigos/{codigo}/canjear",
    response_model=CanjeResponse,
)
def canjear_codigo(
    codigo: str,
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> CanjeResponse:
    business = get_staff_business(session, claims)
    redeemed: CodigoRecompensa = redeem_reward_code(session, business, codigo)
    assert redeemed.fecha_reclamo is not None
    return CanjeResponse(
        codigo=redeemed.codigo,
        estado="RECLAMADO",
        fecha_reclamo=redeemed.fecha_reclamo,
    )


@router.post(
    "/codigos/sincronizar-offline",
    response_model=SincronizarOfflineResponse,
)
def sincronizar_codigos_offline(
    payload: SincronizarOfflineRequest,
    claims: dict = Depends(authenticated_claims),
    session: Session = Depends(get_db),
) -> SincronizarOfflineResponse:
    business = get_staff_business(session, claims)
    results = sync_offline_redemptions(session, business, payload.eventos)
    return SincronizarOfflineResponse(resultados=results)
