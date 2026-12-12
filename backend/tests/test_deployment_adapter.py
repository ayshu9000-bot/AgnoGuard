"""Deployment readiness: source rules, health endpoint, Dockerfile lint, and a full run."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.sandbox import docker
from app.testing.adapters import security_parsers as P
from app.testing.adapters.deployment_adapter import DeploymentOptions, _health_result, source_results

from .conftest import make_zip, wait_ready, wait_run


def _by(results):
    return {r.name: r for r in results}


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def test_options():
    assert DeploymentOptions.model_validate({}).dockerfile_lint is True
    assert DeploymentOptions.model_validate({"healthPaths": ["/ping"]}).health_paths == ["/ping"]
    for bad in ({"healthPaths": ["http://evil/x"]}, {"healthPaths": ["//evil"]}, {"healthPaths": ["/a"] * 6}, {"requestTimeout": 99}):
        with pytest.raises(ValidationError):
            DeploymentOptions.model_validate(bad)


def test_a_bare_project_shows_every_gap(tmp_path):
    root = _tree(tmp_path / "ws" / "app", {"main.py": "import os\nos.environ['DB_URL']\n"})
    res = _by(source_results(root, tmp_path / "ws", {"containerFiles": [], "packageManagers": ["pip"], "dependencyCounts": {"python": ["flask"]}, "envVars": ["DB_URL"], "testConfigs": []}))
    assert res["Dockerfile"].status == "failed" and res["Dockerfile"].severity == "medium"
    assert res[".dockerignore"].status == "skipped"  # nothing to check without a Dockerfile: not a pass
    assert res["Pinned dependencies (python)"].status == "failed"
    assert res["Environment variables documented"].status == "failed" and "DB_URL" in res["Environment variables documented"].description
    for name in ("Continuous integration", "Automated tests", "README"):
        assert res[name].status == "failed" and res[name].severity == "low"
    assert not any(r.status == "passed" for r in res.values())


def test_a_well_prepared_project_passes(tmp_path):
    root = _tree(tmp_path / "ws" / "app", {
        "Dockerfile": "FROM python:3.12-slim\n", ".dockerignore": ".git\n", "requirements.txt": "flask==3.0.0\nrequests==2.31.0  # pinned\n",
        ".env.example": "DB_URL=\n", "README.md": "# app\n", "tests/test_a.py": "def test_a(): pass\n", ".github/workflows/ci.yml": "on: push\n",
    })  # fmt: skip
    d = {"containerFiles": ["Dockerfile"], "packageManagers": ["pip"], "dependencyCounts": {"python": ["flask"]}, "envVars": ["DB_URL"], "testConfigs": []}
    res = _by(source_results(root, tmp_path / "ws", d))
    assert {r.status for r in res.values()} == {"passed"}, {k: v.status for k, v in res.items()}


def test_repo_level_files_above_the_source_folder_count_but_never_above_the_workspace(tmp_path):
    ws = tmp_path / "ws"
    _tree(ws, {"repo/.github/workflows/ci.yml": "on: push\n", "repo/README.md": "x\n", "repo/api/main.py": "x = 1\n"})
    _tree(tmp_path, {"README.md": "outside the workspace\n"})  # must not be found
    res = _by(source_results(ws / "repo" / "api", ws, {"containerFiles": [], "packageManagers": [], "testConfigs": []}))
    assert res["Continuous integration"].status == "passed" and res["README"].status == "passed"  # found in the repo folder above
    res2 = _by(source_results(ws / "repo" / "api", ws / "repo" / "api", {"containerFiles": [], "packageManagers": [], "testConfigs": []}))
    assert res2["README"].status == "failed"  # ceiling = the folder itself: nothing above is read


def test_lockfile_rules(tmp_path):
    root = _tree(tmp_path / "ws" / "app", {"package.json": "{}", "package-lock.json": "{}"})
    ok = _by(source_results(root, tmp_path / "ws", {"containerFiles": [], "packageManagers": ["npm"], "testConfigs": []}))
    assert ok["Pinned dependencies (npm)"].status == "passed"
    root2 = _tree(tmp_path / "ws2" / "app", {"package.json": "{}"})
    bad = _by(source_results(root2, tmp_path / "ws2", {"containerFiles": [], "packageManagers": ["npm"], "testConfigs": []}))
    assert bad["Pinned dependencies (npm)"].status == "failed"
    none = _by(source_results(root2, tmp_path / "ws2", {"containerFiles": [], "packageManagers": ["maven"], "testConfigs": []}))
    assert none["Pinned dependencies"].status == "skipped"  # unsupported: skipped, never passed


HADOLINT = json.dumps([
    {"code": "DL3007", "column": 1, "file": "/src/Dockerfile", "level": "warning", "line": 1, "message": "Using latest is prone to errors"},
    {"code": "DL3002", "column": 1, "file": "/src/Dockerfile", "level": "error", "line": 4, "message": "Last USER should not be root"},
    {"code": "DL3059", "column": 1, "file": "/src/Dockerfile", "level": "style", "line": 6, "message": "Multiple consecutive RUN"},
])  # fmt: skip


def test_hadolint_parser():
    found = P.parse_hadolint("some warning\n" + HADOLINT + "\n")
    assert [(f.rule, f.severity, f.location) for f in found] == [("DL3007", "low", "Dockerfile:1"), ("DL3002", "medium", "Dockerfile:4"), ("DL3059", "info", "Dockerfile:6")]
    assert P.parse_hadolint("") == [] and P.parse_hadolint("garbage") is None  # nothing printed = clean; unreadable = error


def test_health_endpoint_is_found_and_a_catch_all_page_is_not_one(buggy_url, no_spec_url):
    opts = DeploymentOptions.model_validate({})
    found = _health_result(buggy_url, opts, {})
    assert found.status == "passed" and "/health" in found.description
    missing = _health_result(no_spec_url, opts, {})
    assert missing.status == "failed" and missing.severity == "medium" and "Tried: /health" in missing.actual


def _register(client, files, checks="deployment") -> str:
    r = client.post("/api/v1/products/zip", files={"file": ("p.zip", make_zip(files), "application/zip")}, data={"name": "dep", "checks": checks, "ownerEmail": "owner@example.com"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    wait_ready(client, pid)
    return pid


def test_run_needs_a_running_app_and_is_refused_on_production(client, monkeypatch, buggy_url):
    from app.config import settings

    monkeypatch.setattr(settings, "auto_run_checks", False)
    pid = _register(client, {"p/main.py": "print(1)\n"})
    caps = {c["key"]: c for c in client.get(f"/api/v1/products/{pid}").json()["capabilities"]}
    assert caps["deployment"]["status"] == "needs-target"
    refused = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "deployment", "options": {}})
    assert refused.status_code == 409 and "sandbox or live URL" in refused.json()["detail"]
    client.put(f"/api/v1/products/{pid}/target", json={"url": buggy_url, "environment": "production", "authorized": True})
    blocked = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "deployment", "options": {}})
    assert blocked.status_code == 409 and "production" in blocked.json()["detail"].lower()
    client.delete(f"/api/v1/products/{pid}")


@pytest.mark.skipif(not docker.status()[0], reason="Docker not available")
def test_real_run_with_dockerfile_lint(client, monkeypatch, buggy_url):
    from app.config import settings

    monkeypatch.setattr(settings, "auto_run_checks", False)
    monkeypatch.setattr(settings, "sandbox_autostart", False)  # the sample Dockerfile must not be built
    pid = _register(client, {"p/Dockerfile": "FROM python:latest\nRUN pip install flask\nCOPY . /app\nCMD [\"python\", \"/app/main.py\"]\n", "p/main.py": "print(1)\n", "p/requirements.txt": "flask\n"})
    client.put(f"/api/v1/products/{pid}/target", json={"url": buggy_url, "environment": "staging", "authorized": True})
    started = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "deployment", "options": {}})
    assert started.status_code == 201, started.text
    run = wait_run(client, started.json()["id"], timeout=300)
    assert run["status"] == "completed", run
    by = {r["name"]: r for r in run["results"]}
    assert by["Health endpoint"]["status"] == "passed" and by["App answers requests"]["status"] == "passed"
    assert by["App builds and starts"]["status"] == "skipped"  # a Live URL: the build wasn't checked
    assert by["Dockerfile"]["status"] == "passed" and by[".dockerignore"]["status"] == "failed"
    lint = [r for r in run["results"] if r["name"].startswith("Dockerfile: ")]
    assert any(r["code"] == "DL3007" for r in lint), [r["name"] for r in run["results"]]  # "latest" tag found by Hadolint
    assert run["summary"]["failed"] >= 3 and any(a["name"] == "deployment-checks.json" for a in run["artifacts"])
    client.delete(f"/api/v1/products/{pid}")
