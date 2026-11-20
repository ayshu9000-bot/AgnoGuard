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
# Never use the real keys from backend/.env in tests (no AI calls, no GitHub token).
os.environ["AGNOGUARD_AI_API_KEY"] = ""
os.environ["AGNOGUARD_GITHUB_TOKEN"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

HEADERS = {"X-AgnoGuard-Client": "test"}


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        c.headers.update(HEADERS)
        yield c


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


def wait_ready(client: TestClient, product_id: str, timeout: float = 30) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/products/{product_id}").json()
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.2)
    raise AssertionError("product did not finish processing")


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
