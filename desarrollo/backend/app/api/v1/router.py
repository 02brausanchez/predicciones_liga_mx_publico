from fastapi import APIRouter

from app.api.v1.admin import router as admin_router
from app.api.v1.personal import router as personal_router
from app.api.v1.publico import router as publico_router


router = APIRouter(prefix="/api/v1")
router.include_router(publico_router)
router.include_router(personal_router)
router.include_router(admin_router)
