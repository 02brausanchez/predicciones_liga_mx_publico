import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.api_deportiva_srv import sync_matches
from app.services.evaluacion_srv import expire_rewards


logger = logging.getLogger(__name__)
scheduler = BackgroundScheduler(timezone="America/Mexico_City")


def _run_job(job, name: str) -> None:
    session: Session
    try:
        with SessionLocal() as session:
            job(session)
    except Exception:
        logger.exception("Falló la tarea programada %s.", name)


def start_scheduler() -> None:
    if scheduler.running:
        return
    settings = get_settings()
    scheduler.add_job(
        lambda: _run_job(sync_matches, "sincronización deportiva"),
        "interval",
        minutes=settings.sports_sync_interval_minutes,
        id="sports-match-sync",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        lambda: _run_job(expire_rewards, "expiración de códigos"),
        "interval",
        hours=1,
        id="reward-expiration",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.start()


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
