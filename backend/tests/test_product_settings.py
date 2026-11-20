"""Per-product settings: app environment variables and test headers."""

from pathlib import Path

import pytest

from app.sandbox import docker

from .conftest import _serve, make_zip, wait_ready, wait_run
from .test_sandbox import _register, _wait_sandbox, fake_docker  # noqa: F401  (fixture)
from .targets.auth_api import KEY

APP_WITH_ENV = {
    "bot/requirements.txt": "flask\n",
    "bot/app.py": "import os\nfrom flask import Flask\nkey = os.getenv('GEMINI_API_KEY')\nmodel = os.environ['MODEL_NAME']\napp = Flask(__name__)\n",
    "bot/.env.example": "GEMINI_API_KEY=\nexport SENTRY_DSN=x\n",
}


def _settings(client, pid):
    return client.get(f"/api/v1/products/{pid}/settings").json()


def test_crud_validation_and_secrets_never_returned(client):
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("a.zip", make_zip(APP_WITH_ENV), "application/zip")},
        data={"name": "bot", "checks": "api", "ownerEmail": "o@e.co"},
    ).json()["id"]
    wait_ready(client, pid)
    s = _settings(client, pid)
    assert s["items"] == [] and s["suggested"] == ["GEMINI_API_KEY", "MODEL_NAME", "SENTRY_DSN"]  # from the code and .env.example

    url = f"/api/v1/products/{pid}/settings"
    r = client.put(url, json={"scope": "app", "name": "GEMINI_API_KEY", "value": "AIzaSy-very-secret-0001", "secret": True})
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert item == {**item, "name": "GEMINI_API_KEY", "secret": True, "value": None, "hint": "…0001"}
    assert "very-secret" not in r.text and "very-secret" not in client.get(url).text
    assert r.json()["suggested"] == ["MODEL_NAME", "SENTRY_DSN"]

    client.put(url, json={"scope": "app", "name": "MODEL_NAME", "value": "gemini-pro", "secret": False})
    assert {i["name"]: i["value"] for i in _settings(client, pid)["items"]}["MODEL_NAME"] == "gemini-pro"  # plain values are shown

    for bad in (
        {"scope": "app", "name": "PATH", "value": "x"},
        {"scope": "app", "name": "PORT", "value": "1"},
        {"scope": "app", "name": "bad name", "value": "x"},
        {"scope": "app", "name": "OK", "value": "two\nlines"},
        {"scope": "test", "name": "Host", "value": "evil"},
        {"scope": "test", "name": "Bad Header", "value": "x"},
        {"scope": "other", "name": "X", "value": "x"},
    ):
        assert client.put(url, json=bad).status_code == 422, bad

    # Stored encrypted; the audit log has the name but never the value.
    from app.db import SessionLocal
    from app.models import AuditLog, ProductSetting

    with SessionLocal() as db:
        row = db.get(ProductSetting, (pid, "app", "GEMINI_API_KEY"))
        assert "very-secret" not in row.value
        assert not any("very-secret" in str(a.detail) for a in db.query(AuditLog).all())

    assert client.delete(f"{url}/app/GEMINI_API_KEY").json()["suggested"][0] == "GEMINI_API_KEY"
    assert client.delete(f"{url}/app/GEMINI_API_KEY").status_code == 404
    client.delete(f"/api/v1/products/{pid}")


def test_app_settings_reach_the_container_and_are_hidden_from_logs(client, fake_docker, monkeypatch):  # noqa: F811
    seen: dict = {}
    real_run_args = docker.run_args

    def spy(image, name, product_id, ports, env, env_file=None, **kwargs):
        seen["env_file"] = env_file
        seen["content"] = env_file.read_text() if env_file else None
        args = real_run_args(image, name, product_id, ports, env, env_file, **kwargs)
        seen["args"] = args
        return args

    monkeypatch.setattr(docker, "run_args", spy)
    monkeypatch.setattr(docker, "logs", lambda c, tail=300: "starting with key AIzaSy-very-secret-0002\n")
    pid = _register(client)
    wait_ready(client, pid)
    client.delete(f"/api/v1/products/{pid}/sandbox")
    client.put(f"/api/v1/products/{pid}/settings", json={"scope": "app", "name": "GEMINI_API_KEY", "value": "AIzaSy-very-secret-0002"})
    client.post(f"/api/v1/products/{pid}/sandbox")
    assert _wait_sandbox(client, pid)["sandbox"]["status"] == "running"

    assert seen["content"] == "GEMINI_API_KEY=AIzaSy-very-secret-0002\n"
    assert "--env-file" in seen["args"] and not any("very-secret" in a for a in seen["args"])  # never on the command line
    assert not Path(seen["env_file"]).exists()  # deleted once the container started
    assert "AIzaSy-very-secret-0002" not in client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    assert _settings(client, pid)["restartNeeded"] is False
    client.put(f"/api/v1/products/{pid}/settings", json={"scope": "app", "name": "GEMINI_API_KEY", "value": "AIzaSy-changed-0003"})
    assert _settings(client, pid)["restartNeeded"] is True  # the running app still has the old value
    client.delete(f"/api/v1/products/{pid}")


@pytest.fixture(scope="module")
def auth_url():
    from tests.targets.auth_api import app as auth

    server, url = _serve(auth)
    yield url
    server.should_exit = True


def _auth_product(client, url) -> str:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("p.zip", make_zip({"svc/requirements.txt": "fastapi\n", "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}), "application/zip")},
        data={"name": "auth", "checks": "api,performance", "ownerEmail": "o@e.co"},
    ).json()["id"]
    wait_ready(client, pid)
    client.put(f"/api/v1/products/{pid}/target", json={"url": url, "environment": "staging", "authorized": True})
    return pid


def test_test_headers_unlock_endpoints_behind_a_login(client, auth_url):
    pid = _auth_product(client, auth_url)
    start = lambda: client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 20, "seed": 7}})  # noqa: E731

    # Without the header every request is refused (401), so the crash behind the login stays hidden.
    run = wait_run(client, start().json()["id"])
    assert run["status"] == "completed"
    assert not any("Server error" in r["name"] for r in run["results"]), [r["name"] for r in run["results"]]

    client.put(f"/api/v1/products/{pid}/settings", json={"scope": "test", "name": "X-Api-Key", "value": KEY})
    run = wait_run(client, start().json()["id"])
    assert run["status"] == "completed", run
    assert any(r["name"].startswith("GET /items/{item_id}") and r["status"] == "failed" for r in run["results"]), [r["name"] for r in run["results"]]
    # The key is in no result and no stored evidence file.
    assert KEY not in str(run["results"])
    for a in run["artifacts"]:
        assert KEY not in client.get(f"/api/v1/test-runs/{run['id']}/artifacts/{a['name']}").text, a["name"]

    perf = wait_run(client, client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "performance", "options": {"users": 2, "durationSeconds": 15, "paths": ["/items/1"]}}).json()["id"])
    assert perf["status"] == "completed" and perf["summary"]["errorRate"] == 0  # 200s, not 401s
    config = client.get(f"/api/v1/test-runs/{perf['id']}/artifacts/locust-config.json").text
    assert '"X-Api-Key"' in config and KEY not in config
    client.delete(f"/api/v1/products/{pid}")
