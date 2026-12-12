import io
import os
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

# Isolated data dir per test session — must be set before the app is imported.
os.environ["AGNOGUARD_DATA_DIR"] = tempfile.mkdtemp(prefix="agnoguard-test-")
# Tests never build real images by accident; sandbox tests turn this on themselves.
os.environ["AGNOGUARD_SANDBOX_AUTOSTART"] = "false"
os.environ["AGNOGUARD_AUTO_RUN_CHECKS"] = "false"  # tests start runs themselves; test_autorun turns it on
os.environ["AGNOGUARD_CONFIRM_BEFORE_RUN"] = "false"  # tests start runs themselves; test_preflight turns it on
os.environ["AGNOGUARD_REPORT_PDF"] = "false"  # PDFs need the browser container; test_reports turns it on
os.environ["AGNOGUARD_UI_AGENT"] = "agnoguard"  # Browser Use tests choose it per run (test_browser_use.py)
# Never use the real keys from backend/.env in tests (no AI calls, no GitHub token).
os.environ["AGNOGUARD_AI_API_KEY"] = ""
os.environ["AGNOGUARD_GITHUB_TOKEN"] = ""
# A throwaway passport signing key; tests of missing keys remove it themselves.
os.environ["AGNOGUARD_PASSPORT_SIGNING_KEYS"] = '{"test": "dGVzdC1vbmx5LXBhc3Nwb3J0LXNpZ25pbmcta2V5LTAwMDE="}'
os.environ["AGNOGUARD_PASSPORT_SIGNING_ACTIVE_KEY_ID"] = "test"
# Nor this computer's Android SDK, Maestro or JDK from backend/.env: mobile tests choose their own.
for _var in ("AGNOGUARD_ANDROID_SDK_DIR", "AGNOGUARD_MAESTRO_PATH", "AGNOGUARD_JAVA_HOME"):
    os.environ[_var] = ""


# Never the real database. SQLite in the temporary data dir by default. To run the suite on
# PostgreSQL, set AGNOGUARD_TEST_POSTGRES_URL to a server you own (a fresh database is created
# per session and dropped afterwards).
def _fresh_postgres(server_url: str) -> tuple[str, str]:
    import secrets as _secrets

    import psycopg
    from sqlalchemy.engine import make_url

    name = f"agnoguard_test_{_secrets.token_hex(4)}"
    url = make_url(server_url)
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database or "postgres", autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    return url.set(database=name).render_as_string(hide_password=False), name


_PG_SERVER = os.environ.get("AGNOGUARD_TEST_POSTGRES_URL", "")
_PG_TEST_DB = None
if _PG_SERVER:
    os.environ["AGNOGUARD_DATABASE_URL"], _PG_TEST_DB = _fresh_postgres(_PG_SERVER)
else:
    os.environ["AGNOGUARD_DATABASE_URL"] = ""  # ignore the real database in backend/.env


def pytest_sessionfinish(session, exitstatus):
    if not _PG_TEST_DB:
        return
    import psycopg
    from sqlalchemy.engine import make_url

    from app.db import engine

    engine.dispose()
    url = make_url(_PG_SERVER)
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database or "postgres", autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{_PG_TEST_DB}" WITH (FORCE)')

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

HEADERS = {"X-AgnoGuard-Client": "test"}
ADMIN = {"name": "Test Admin", "email": "admin@example.com", "password": "admin-password-1"}


@pytest.fixture(scope="session")
def app_client():
    """Signed-out client (first-run setup already done)."""
    with TestClient(app) as c:
        c.headers.update(HEADERS)
        r = c.post("/api/v1/auth/setup", json=ADMIN)
        assert r.status_code == 201, r.text
        c.cookies.clear()
        yield c


@pytest.fixture(scope="session")
def client(app_client):
    """Signed in as the first admin. Has its own cookie jar."""
    c = TestClient(app)
    c.headers.update(HEADERS)
    r = c.post("/api/v1/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    assert r.status_code == 200, r.text
    yield c


def signed_in(client: TestClient, role: str, email: str | None = None) -> TestClient:
    """A new user with `role`, created by the admin `client`, signed in on its own client."""
    import secrets

    email = email or f"{role}-{secrets.token_hex(4)}@example.com"
    r = client.post("/api/v1/users", json={"name": role.title(), "email": email, "role": role, "password": "user-password-1"})
    assert r.status_code == 201, r.text
    c = TestClient(app)
    c.headers.update(HEADERS)
    assert c.post("/api/v1/auth/login", json={"email": email, "password": "user-password-1"}).status_code == 200
    c.user_id = r.json()["id"]  # type: ignore[attr-defined]
    return c


def make_zip(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


SAMPLE_APP = {
    "shopflow/package.json": '{"name":"web","scripts":{"dev":"vite"},"dependencies":{"react":"18.3.0"},"devDependencies":{"vite":"5.0.0","@playwright/test":"1.0.0"}}',
    "shopflow/src/App.tsx": "export const App = () => null;",
    "shopflow/index.html": "<html></html>",
    "shopflow/api/requirements.txt": "fastapi==0.115.0\nuvicorn[standard]>=0.30  # server\n",
    "shopflow/api/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
    "shopflow/api/openapi.yaml": "openapi: 3.1.0\ninfo:\n  title: ShopFlow\npaths:\n  /items:\n    get: {}\n    post: {}\n",
    "shopflow/playwright.config.ts": "export default {}",
    "shopflow/node_modules/ignored/index.js": "x",
}


def mark_built(product_id: str) -> None:
    """Pretend the app finished building, for tests that don't build a real image."""
    from app.db import SessionLocal
    from app.models import Sandbox

    with SessionLocal() as db:
        sb = db.get(Sandbox, product_id) or Sandbox(product_id=product_id)
        sb.status, sb.url = "running", "http://127.0.0.1:9"
        db.add(sb)
        db.commit()


def wait_ready(client: TestClient, product_id: str, timeout: float = 30) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/products/{product_id}").json()
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.2)
    raise AssertionError("product did not finish processing")


@pytest.fixture
def planned_agent(monkeypatch):
    """A planned (not built) agent, so the rule that it can never run stays tested."""
    from app import agents
    from app.agent_platform import registry

    extra = (*agents.AGENTS, agents.AgentDef("planned-probe", "Planned Probe", "security", False, True, "Not built.", "Never runs.", "Amazon Q Developer"))
    monkeypatch.setattr(agents, "AGENTS", extra)
    monkeypatch.setattr(registry, "LEGACY_AGENTS", extra)
    return "planned-probe"


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path


def _serve(app) -> tuple[object, str]:
    """Run an ASGI app on a free local port in a background thread."""
    import socket
    import threading

    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}"


@pytest.fixture(scope="session")
def buggy_url():
    from tests.targets.buggy_api import app as buggy

    server, url = _serve(buggy)
    yield url
    server.should_exit = True


@pytest.fixture(scope="session")
def no_spec_url():
    from tests.targets.no_spec_api import app as plain

    server, url = _serve(plain)
    yield url
    server.should_exit = True


def wait_run(client: TestClient, run_id: str, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/test-runs/{run_id}").json()
        if body["status"] not in ("queued", "running"):
            return body
        time.sleep(0.5)
    raise AssertionError("run did not finish")
