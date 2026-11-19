from fastapi import APIRouter

from . import platform, products, settings, testing

router = APIRouter()
router.include_router(platform.router)
router.include_router(products.router)
router.include_router(settings.router)
router.include_router(testing.router)
