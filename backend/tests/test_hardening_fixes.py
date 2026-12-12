"""Tests for fixes found by the security review that had none of their own."""

import io
import subprocess
import tarfile

import pytest
from fastapi.testclient import TestClient

from app.api import llm_proxy as relay
from app.db import SessionLocal
from app.main import app
from app.models import Product, Report
from app import reports
from app.testing.adapters import security_adapter

from .conftest import HEADERS
from .test_release_gate import _product


def _scanned_files(root, monkeypatch) -> set[str]:
    """What _copy_source would send into the scanner container."""
    sent: dict[str, bytes] = {}

    def fake_run(args, stdin=None, **_):
        sent["tar"] = stdin.read()
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(security_adapter.subprocess, "run", fake_run)
    assert security_adapter._copy_source(root, "box")
    with tarfile.open(fileobj=io.BytesIO(sent["tar"])) as archive:
        return set(archive.getnames())


def test_a_repository_cannot_hide_files_from_the_scanners(tmp_path, monkeypatch):
    shipped = ["vendor/a.php", "bin/run.sh", "env/s.py", "target/x.java", "dist/app.js", "build/b.js", "main.py"]
    hidden = [".gitleaks.toml", ".gitleaksignore", "osv-scanner.toml", ".trivyignore", ".semgrepignore", "sub/.gitleaks.toml"]
    for name in [*shipped, *hidden, "node_modules/dep.js", ".git/config"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert _scanned_files(tmp_path, monkeypatch) == set(shipped)


@pytest.mark.parametrize(("token", "expected"), [("nope", 401), ("agr_forged", 413)])
def test_the_model_relay_refuses_early_and_stops_reading(token, expected):
    response = TestClient(app).post(
        "/api/v1/llm-proxy/v1/chat/completions",
        content=b"x" * (relay.MAX_BODY + 1),
        headers={**HEADERS, "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == expected


@pytest.mark.parametrize("name", ["=HYPERLINK(1)", "+1", "-1", "@x"])
def test_a_product_name_is_never_a_spreadsheet_formula(client, name):
    product_id, assessment_id = _product(client)
    with SessionLocal() as db:
        db.get(Product, product_id).name = name
        db.commit()
        text = reports.build_csv(db, Report(id="rpt_x", assessment_id=assessment_id, product_id=product_id))
    for line in text.splitlines():
        assert not line.lstrip('"').startswith(name), line


# ── Crashes found by fuzzing the running API ─────────────────────────────────
HUGE = 10**30


@pytest.mark.parametrize(
    "path",
    [f"/api/v1/agent-runs?offset={HUGE}", f"/api/v1/audit?offset={HUGE}", f"/api/v1/agents/threat-modelling/versions/{HUGE}"],
)
def test_a_huge_number_is_refused_not_a_crash(client, path):
    assert client.get(path).status_code in (404, 422)


def test_an_agent_run_for_an_unknown_assessment_is_not_a_crash(client):
    product_id, _ = _product(client)
    response = client.post("/api/v1/agents/threat-modelling/runs", json={"product_id": product_id, "assessment_id": "asm_nope"})
    assert response.status_code in (404, 409)
