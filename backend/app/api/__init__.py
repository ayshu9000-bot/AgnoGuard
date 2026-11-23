from fastapi import APIRouter

from . import auth, plans, platform, products, reports, settings, testing

router = APIRouter()
router.include_router(reports.router)
router.include_router(auth.router)
router.include_router(platform.router)
router.include_router(products.router)
router.include_router(settings.router)
router.include_router(testing.router)
router.include_router(plans.router)
