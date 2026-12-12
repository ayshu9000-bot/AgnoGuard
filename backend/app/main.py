import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import reports as _report_jobs  # noqa: F401  (registers the report job handler)
from .agent_platform import runtime as agent_runtime
from .api import router
from .config import settings
from .db import SessionLocal, init_db
from .jobs import runner
from .orchestration import autonomous as _autonomous_jobs  # noqa: F401
from .orchestration import service as orchestration
from .products import service as _product_jobs  # noqa: F401  (registers job handlers)
from .sandbox import service as sandbox
from .testing import service as _testing_jobs  # noqa: F401

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.ensure_dirs()
    init_db()
    sandbox.cleanup_on_start()
    runner.start()
    agent_runtime.reconcile_runs()
    with SessionLocal() as db:
        orchestration.reconcile_workflows(db)
    sandbox.reaper.start()
    yield
    sandbox.reaper.stop()
    runner.stop()


app = FastAPI(title="AgnoGuard API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-AgnoGuard-Client"],
)

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def require_client_header(request: Request, call_next):
    """State-changing requests must carry X-AgnoGuard-Client.

    Browsers can't add custom headers cross-site without a CORS preflight, which
    we only allow for the frontend's origins — this blocks drive-by form posts
    from other websites to the local API.
    """
    # The model relay is called by AgnoGuard's own gateway container, with a one-time run token instead.
    relay = request.url.path == "/api/v1/llm-proxy/v1/chat/completions"
    if request.method not in _SAFE_METHODS and request.url.path.startswith("/api/") and not relay and not request.headers.get("x-agnoguard-client"):
        _ = await request.body()
        return JSONResponse({"detail": "Missing X-AgnoGuard-Client header."}, status_code=403)
    return await call_next(request)


@app.exception_handler(OverflowError)
async def number_out_of_range(_: Request, __: OverflowError) -> JSONResponse:
    return JSONResponse({"detail": "A number in the request is out of range."}, status_code=422)


app.include_router(router, prefix="/api/v1")
