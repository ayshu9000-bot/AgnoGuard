"""Read-only settings. Everything is configured in backend/.env; the UI only shows it."""

from fastapi import APIRouter, Depends

from .. import ai_settings
from ..config import settings
from ..schemas import AiSettingsOut, AiTestOut, ConfigOut
from ..security import User, current_user

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/ai", response_model=AiSettingsOut)
def get_ai(_: User = Depends(current_user)) -> AiSettingsOut:
    return AiSettingsOut(**ai_settings.status())


@router.post("/ai/test", response_model=AiTestOut)
async def test_ai(_: User = Depends(current_user)) -> AiTestOut:
    key = ai_settings.get_api_key()
    if not key:
        return AiTestOut(ok=False, message="No key in backend/.env")
    ok, message = await ai_settings.verify_key(ai_settings.get_provider(), key)
    ai_settings.set_verified(ok)
    return AiTestOut(ok=bool(ok), message=message)


@router.get("/config", response_model=ConfigOut)
def get_config(_: User = Depends(current_user)) -> ConfigOut:
    """Non-secret settings the UI needs or shows. Secrets are reported only as set / not set."""
    return ConfigOut(
        max_upload_mb=settings.max_upload_mb,
        upload_formats=[f.lower().lstrip(".") for f in settings.upload_formats],
        max_extracted_mb=settings.max_extracted_mb,
        max_files=settings.max_files,
        github_token_set=bool(settings.github_token and settings.github_token.get_secret_value().strip()),
        sandbox_memory=settings.sandbox_memory,
        sandbox_cpus=settings.sandbox_cpus,
        sandbox_ttl_minutes=settings.sandbox_ttl_minutes,
        sandbox_build_timeout_s=settings.sandbox_build_timeout_s,
        sandbox_autostart=settings.sandbox_autostart,
        auto_run_checks=settings.auto_run_checks,
        auto_api_seconds=settings.auto_api_seconds,
        auto_perf_users=settings.auto_perf_users,
        auto_perf_seconds=settings.auto_perf_seconds,
    )
