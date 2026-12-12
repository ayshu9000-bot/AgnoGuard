from pathlib import Path

from app.config import settings
from app.products import preflight


def _tree(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hi')")
    (root / ".env").write_text("KEY=1")
    (root / ".env.example").write_text("KEY=")
    (root / "certs").mkdir()
    (root / "certs" / "server.pem").write_text("x")
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "node_modules" / "left-pad" / "index.js").write_text("x" * 2048)
    return root


def test_report_lists_skipped_folders_and_secret_files_by_name(tmp_path):
    report = preflight.build(_tree(tmp_path), {"frameworks": ["FastAPI"], "startCommands": [{"command": "uvicorn app:app"}]}, confirmed=False)
    assert [s["path"] for s in report["skipped"]] == ["node_modules"] and report["skipped"][0]["files"] == 1
    assert sorted(report["secretFiles"]) == [".env", "certs/server.pem"]  # the .example template is ignored
    assert report["entryPoints"] == ["uvicorn app:app"] and report["frameworks"] == ["FastAPI"]
    assert "not read" in report["secretsChecked"] and report["confirmed"] is False


def test_lists_come_from_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "exclude_dirs", ["certs"])
    monkeypatch.setattr(settings, "secret_file_patterns", ["*.js"])
    report = preflight.build(_tree(tmp_path), {}, confirmed=True)
    assert [s["path"] for s in report["skipped"]] == ["certs"]
    assert report["secretFiles"] == ["node_modules/left-pad/index.js"] and report["confirmed"] is True


def test_awaiting_confirmation_only_for_an_unconfirmed_report():
    assert preflight.awaiting_confirmation({"preflight": {"confirmed": False}})
    assert not preflight.awaiting_confirmation({"preflight": {"confirmed": True}})
    assert not preflight.awaiting_confirmation({})  # products analysed before pre-flight existed
    assert not preflight.awaiting_confirmation(None)


def test_nothing_starts_until_the_owner_confirms(client, monkeypatch):
    from unittest.mock import MagicMock

    from .conftest import SAMPLE_APP, make_zip, wait_ready

    monkeypatch.setattr(settings, "confirm_before_run", True)
    started = MagicMock()
    monkeypatch.setattr("app.sandbox.service.maybe_autostart", started)

    r = client.post(
        "/api/v1/products/zip",
        files={"file": ("app.zip", make_zip(SAMPLE_APP), "application/zip")},
        data={"name": "Pre", "environment": "development", "riskTier": "tier_3", "checks": "security", "ownerEmail": "o@example.com"},
    )
    assert r.status_code == 201, r.text
    product = wait_ready(client, r.json()["id"])
    report = product["discovery"]["preflight"]
    assert product["status"] == "ready" and report["confirmed"] is False
    assert any(s["path"].endswith("node_modules") for s in report["skipped"])
    started.assert_not_called()

    confirmed = client.post(f"/api/v1/products/{product['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["discovery"]["preflight"]["confirmed"] is True
    started.assert_called_once()
    assert client.post(f"/api/v1/products/{product['id']}/confirm").status_code == 409  # nothing left to confirm
