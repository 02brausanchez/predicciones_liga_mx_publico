import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.v1.router import router as api_router
from app.core.database import get_db
from app.services.scheduler_srv import start_scheduler, stop_scheduler


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title="Sistema de Predicciones Deportivas", lifespan=lifespan)
app.include_router(api_router)


@app.get("/health", include_in_schema=False)
def health_check(session: Session = Depends(get_db)) -> JSONResponse:
    """Salud real: el healthcheck de Docker marca `unhealthy` si PostgreSQL no responde."""
    try:
        session.execute(text("SELECT 1"))
    except Exception as error:
        logger.warning("Healthcheck sin base de datos: %s", type(error).__name__)
        return JSONResponse(
            status_code=503, content={"status": "error", "database": "unavailable"}
        )
    return JSONResponse(content={"status": "ok", "database": "ok"})
