"""The test login: stored like any product secret, used by the web crawler and by mobile flows,
and reported plainly (passed, blocked with the reason, or "needs a test login")."""

from app.db import SessionLocal
from app.product_settings import login_config
from app.testing.adapters.mobile_ui_adapter import _app_id, login_flow
from app.testing.adapters.ui_adapter import login_results

from .conftest import make_zip, wait_ready

APP = {"app.py": "print('hi')\n", "requirements.txt": "flask\n"}


def _product(client) -> str:
    pid = client.post(
        "/api/v1/products/zip",
        files={"file": ("a.zip", make_zip(APP), "application/zip")},
        data={"name": "login-app", "checks": "ui", "ownerEmail": "o@e.co"},
    ).json()["id"]
    wait_ready(client, pid)
    return pid


def test_login_is_saved_encrypted_and_the_password_is_always_secret(client):
    pid = _product(client)
    url = f"/api/v1/products/{pid}/settings"
    assert client.put(url, json={"scope": "login", "name": "username", "value": "qa@example.com", "secret": False}).status_code == 200
    r = client.put(url, json={"scope": "login", "name": "password", "value": "Sup3r-secret-pw", "secret": False})
    assert r.status_code == 200
    pw = next(i for i in r.json()["items"] if i["scope"] == "login" and i["name"] == "password")
    assert pw["secret"] is True and pw["value"] is None and "Sup3r" not in r.text
    with SessionLocal() as db:
        assert login_config(db, pid) == {"username": "qa@example.com", "password": "Sup3r-secret-pw"}


def test_only_known_login_fields_and_a_path_for_the_login_page(client):
    pid = _product(client)
    url = f"/api/v1/products/{pid}/settings"
    assert client.put(url, json={"scope": "login", "name": "token", "value": "x"}).status_code == 422
    assert client.put(url, json={"scope": "login", "name": "login_path", "value": "https://evil.example/login"}).status_code == 422
    assert client.put(url, json={"scope": "login", "name": "login_path", "value": "/login", "secret": False}).status_code == 200
    with SessionLocal() as db:
        assert login_config(db, pid) is None  # no username or password yet: no login is used


def test_web_login_results_say_what_happened():
    ok = login_results({"login": {"configured": True, "ok": True, "loginPath": "/login", "finalPath": "/home"}, "pages": []}, {})
    assert ok[0].status == "passed" and "/home" in ok[0].description

    refused = login_results({"login": {"configured": True, "ok": False, "loginPath": "/login", "reason": "The login form was still shown"}, "pages": []}, {})
    assert refused[0].status == "blocked" and refused[0].severity == "high" and "still shown" in refused[0].actual

    wall = login_results({"pages": [{"path": "/login", "asksLogin": True}, {"path": "/", "asksLogin": False}]}, {})
    assert wall[0].name == "Needs a test login" and wall[0].status == "blocked" and "/login" in wall[0].description

    assert login_results({"pages": [{"path": "/", "asksLogin": False}]}, {}) == []


def test_mobile_login_flow_never_contains_the_credentials(tmp_path):
    flow = login_flow("com.agnoshin.app", {"username": "qa@example.com", "password": "Sup3r-secret-pw", "submit_button": "id:btn_login", "success_text": "Welcome"})
    assert "qa@example.com" not in flow and "Sup3r" not in flow
    assert "${MAESTRO_AG_USERNAME}" in flow and "${MAESTRO_AG_PASSWORD}" in flow
    assert flow.startswith("appId: com.agnoshin.app") and '"id": "btn_login"' in flow and '"Welcome"' in flow


def test_the_app_id_comes_from_flows_then_gradle_then_the_manifest(tmp_path):
    root = tmp_path / "src"
    (root / "app").mkdir(parents=True)
    (root / "app" / "AndroidManifest.xml").write_text('<manifest package="com.from.manifest"/>', encoding="utf-8")
    assert _app_id(root, []) == "com.from.manifest"
    (root / "app" / "build.gradle").write_text('android { defaultConfig { applicationId "com.from.gradle" } }', encoding="utf-8")
    assert _app_id(root, []) == "com.from.gradle"
    flow = tmp_path / "f.yaml"
    flow.write_text("appId: com.from.flow\n---\n- launchApp\n", encoding="utf-8")
    assert _app_id(root, [flow]) == "com.from.flow"
