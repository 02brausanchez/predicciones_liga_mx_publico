import json
import logging
import threading
from typing import Any
from uuid import UUID

import requests

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
    CodigoRecompensa,
    FaseTorneo,
    Negocio,
    ParticipanteAnonimo,
    Partido,
    Pronostico,
    SuscripcionPush,
)


logger = logging.getLogger(__name__)

# Tiempo máximo por envío: un servicio push lento o malicioso no puede dejar
# colgada la liberación de códigos ni el resto de avisos (SEC-02).
PUSH_TIMEOUT_SECONDS = 5
# Valor que devuelve `_deliver` cuando no hubo respuesta HTTP (timeout, red o
# llaves de la suscripción inválidas).
NO_HTTP_RESPONSE = 0
GONE_STATUSES = frozenset({404, 410})

_http_session: requests.Session | None = None
_http_session_lock = threading.Lock()


def _push_http_session() -> requests.Session:
    """Sesión HTTP compartida (reutiliza conexiones TLS hacia los servicios push)."""
    global _http_session
    with _http_session_lock:
        if _http_session is None:
            _http_session = requests.Session()
        return _http_session


def _vapid_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.vapid_public_key
        and settings.vapid_private_key
        and settings.vapid_claim_email
    )


def _deliver(subscription: SuscripcionPush, payload: dict[str, Any]) -> int | None:
    """Envía un aviso Web Push a una suscripción.

    Devuelve ``None`` si se entregó; si falló, el código HTTP del servicio push
    (p. ej. 404/410 = suscripción caducada) o ``NO_HTTP_RESPONSE`` cuando no hubo
    respuesta. Nunca lanza: un fallo de entrega no afecta la operación.
    """
    from pywebpush import WebPushException, webpush

    settings = get_settings()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_claim_email},
            timeout=PUSH_TIMEOUT_SECONDS,
            requests_session=_push_http_session(),
        )
        return None
    except WebPushException as error:
        response = getattr(error, "response", None)
        status_code = getattr(response, "status_code", None)
        logger.warning(
            "No se pudo entregar una notificación Web Push (HTTP %s).", status_code
        )
        return status_code if isinstance(status_code, int) else NO_HTTP_RESPONSE
    except Exception as error:  # timeout, red, llaves inválidas…
        logger.warning(
            "No se pudo entregar una notificación Web Push: %s", type(error).__name__
        )
        return NO_HTTP_RESPONSE

# Nombres legibles idénticos al catálogo canónico `included-logos.json`.
_CLUB_NAMES = {
    "atlas": "Atlas",
    "atletico-san-luis": "Atlético San Luis",
    "cd-guadalajara": "Chivas Guadalajara",
    "club-america": "Club América",
    "club-leon": "Club León",
    "club-tijuana": "Club Tijuana (Los Xolos)",
    "cruz-azul": "Cruz Azul",
    "fc-juarez": "FC Juárez",
    "monterrey": "Monterrey",
    "necaxa": "Necaxa",
    "pachuca": "Pachuca",
    "puebla": "Puebla",
    "pumas-unam": "Pumas UNAM",
    "queretaro-fc": "Querétaro FC",
    "santos-laguna": "Santos Laguna",
    "tigres-uanl": "Tigres UANL",
    "toluca": "Toluca",
    "atlante": "Atlante",
}


def club_name(slug: str) -> str:
    return _CLUB_NAMES.get(
        slug,
        " ".join(word.capitalize() for word in slug.replace("_", "-").split("-")),
    )


def notify_match_participants(
    session: Session,
    match: Partido,
    *,
    event: str,
) -> int:
    """Notifica a cada dispositivo suscrito con pronóstico en el partido."""
    if not _vapid_configured():
        return 0

    phase = session.get(FaseTorneo, match.fase_id)
    round_name = (
        phase.nombre
        if phase is not None
        else "partido de Liguilla"
    )
    home = club_name(match.equipo_local_slug)
    away = club_name(match.equipo_visitante_slug)
    score = (f"(Local) {home} {match.goles_local_final} vs "
             f"{match.goles_visitante_final} {away} (Visitante)")
    participants = session.execute(
        select(Pronostico, SuscripcionPush, Negocio.slug)
        .join(
            ParticipanteAnonimo,
            ParticipanteAnonimo.id == Pronostico.participante_id,
        )
        .join(
            SuscripcionPush,
            SuscripcionPush.participante_id == ParticipanteAnonimo.id,
        )
        .join(Negocio, Negocio.id == ParticipanteAnonimo.negocio_id)
        .where(Pronostico.partido_id == match.id)
    ).all()
    sent = 0
    released = event == "CODIGOS_LIBERADOS"
    for prediction, subscription, business_slug in participants:
        payload: dict[str, Any] = {
            "title": "Resultado final y premios:" if released else "Resultado del partido:",
            "body": f"{round_name}\n{score}\n{'Acertaste: consultar mis predicciones' if prediction.acertado else 'Consultar mis predicciones'}" if released else f"{round_name}\n{score}\nConsultar mis predicciones",
            "icon": "/logos/notificaciones/resultado-final-y-premios.png" if released else "/logos/notificaciones/resultado-del-partido.png",
            "url": f"/p/{business_slug}?view=history",
        }
        failure = _deliver(subscription, payload)
        if failure is None:
            sent += 1
        elif failure in GONE_STATUSES:
            session.delete(subscription)
    session.commit()
    return sent


def save_subscription(
    session: Session,
    participant: ParticipanteAnonimo,
    endpoint: str,
    p256dh: str,
    auth: str,
) -> SuscripcionPush:
    """Registra (o refresca) la suscripción del navegador para el participante.

    La clave es (participante, endpoint): aceptar una sola vez cubre todas las
    rondas, juegos de serie y futuras Liguillas porque no depende de torneo,
    fase ni partido. Si el mismo navegador participa en el otro negocio, se
    crea otra fila en lugar de mover la existente, de modo que ninguno de los
    dos participantes pierde sus avisos.
    """
    subscription = session.scalar(
        select(SuscripcionPush).where(
            SuscripcionPush.participante_id == participant.id,
            SuscripcionPush.endpoint == endpoint,
        )
    )
    if subscription is None:
        subscription = SuscripcionPush(
            participante_id=participant.id,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
        )
        session.add(subscription)
    else:
        subscription.p256dh = p256dh
        subscription.auth = auth
    session.commit()
    session.refresh(subscription)
    return subscription


def notify_reward_release(
    session: Session,
    codes: list[CodigoRecompensa],
    business_slugs: dict[UUID, str],
) -> int:
    if not _vapid_configured():
        return 0

    sent = 0
    for code in codes:
        subscriptions = session.scalars(
            select(SuscripcionPush).where(
                SuscripcionPush.participante_id == code.participante_id
            )
        ).all()
        for subscription in subscriptions:
            payload: dict[str, Any] = {
                "title": "Resultado final y premios:",
                "body": "Acertaste: consultar mis predicciones",
                "icon": "/logos/notificaciones/resultado-final-y-premios.png",
                "url": f"/p/{business_slugs[code.negocio_id]}?view=history",
            }
            failure = _deliver(subscription, payload)
            if failure is None:
                sent += 1
            elif failure in GONE_STATUSES:
                session.delete(subscription)
    session.commit()
    return sent


def send_test_notification(session: Session) -> dict[str, Any]:
    """Envía una notificación de prueba a todas las suscripciones registradas."""
    settings = get_settings()
    missing = [
        name
        for name, value in (
            ("VAPID_PUBLIC_KEY", settings.vapid_public_key),
            ("VAPID_PRIVATE_KEY", settings.vapid_private_key),
            ("VAPID_CLAIM_EMAIL", settings.vapid_claim_email),
        )
        if not value
    ]
    if missing:
        return {
            "estado": "NO_CONFIGURADO",
            "intentados": 0,
            "enviados": 0,
            "fallidos": 0,
            "detalle": "Faltan variables en .env: " + ", ".join(missing),
            "errores": [],
        }

    subscriptions = session.execute(
        select(SuscripcionPush, Negocio.slug)
        .join(
            ParticipanteAnonimo,
            ParticipanteAnonimo.id == SuscripcionPush.participante_id,
        )
        .join(Negocio, Negocio.id == ParticipanteAnonimo.negocio_id)
        .order_by(SuscripcionPush.creado_en)
    ).all()
    # Un navegador suscrito en ambos negocios recibe una sola prueba.
    unique_subscriptions: dict[str, tuple[SuscripcionPush, str]] = {}
    for subscription, business_slug in subscriptions:
        unique_subscriptions.setdefault(
            subscription.endpoint, (subscription, business_slug)
        )
    subscriptions = list(unique_subscriptions.values())
    sent = 0
    errors: list[dict[str, str]] = []
    expired: list[SuscripcionPush] = []
    for subscription, business_slug in subscriptions:
        payload: dict[str, Any] = {
            "title": "Prueba de notificación Push",
            "body": "Si recibiste este aviso, las notificaciones están funcionando.",
            "url": f"/p/{business_slug}?view=history",
        }
        failure = _deliver(subscription, payload)
        if failure is None:
            sent += 1
            continue
        detail = (
            f"El servicio Push respondió HTTP {failure}."
            if failure != NO_HTTP_RESPONSE
            else "Sin respuesta del servicio Push (tiempo de espera, red o llaves inválidas)."
        )
        errors.append({"suscripcion_id": str(subscription.id), "detalle": detail})
        if failure in GONE_STATUSES:
            expired.append(subscription)

    for subscription in expired:
        for duplicate in session.scalars(
            select(SuscripcionPush).where(
                SuscripcionPush.endpoint == subscription.endpoint
            )
        ):
            session.delete(duplicate)
    session.commit()
    return {
        "estado": (
            "SIN_SUSCRIPCIONES"
            if not subscriptions
            else "EXITO"
            if not errors
            else "PARCIAL"
            if sent
            else "ERROR"
        ),
        "intentados": len(subscriptions),
        "enviados": sent,
        "fallidos": len(errors),
        "detalle": (
            "No hay suscripciones activas para probar."
            if not subscriptions
            else None
        ),
        "errores": errors,
    }
