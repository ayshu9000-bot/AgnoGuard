"""Security checks: parsers, result rules, scanner container limits, and (when Docker is available)
real scans of a small deliberately-vulnerable project."""

import json
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.sandbox import docker
from app.testing.adapters import security_parsers as P
from app.testing.adapters.base import RunContext
from app.testing.adapters.security_adapter import ScanRun, SecurityAdapter, SecurityOptions, scans, to_results


def test_options_and_limits():
    o = SecurityOptions.model_validate({})
    assert (o.code, o.secrets, o.dependencies, o.config, o.web) == (True, True, True, True, False)
    assert not o.needs_approval()
    for bad in ({"maxSeconds": 60}, {"maxSeconds": 5000}, {"webMinutes": 9}, {"maxFindings": 5}):
        with pytest.raises(ValidationError):
            SecurityOptions.model_validate(bad)


def test_scan_plan_follows_the_options():
    keys = lambda **o: [s.key for s in scans(SecurityOptions.model_validate(o))]  # noqa: E731
    assert keys() == ["gitleaks", "semgrep", "osv-scanner", "trivy"]
    assert keys(code=False, dependencies=False) == ["gitleaks", "trivy"]  # config only
    assert keys(secrets=False, code=False, dependencies=False, config=False) == []
    trivy = next(s for s in scans(SecurityOptions.model_validate({"dependencies": False})) if s.key == "trivy")
    assert "misconfig" in trivy.command and "vuln" not in " ".join(trivy.command)
    gitleaks = scans(SecurityOptions.model_validate({}))[0]
    assert gitleaks.network == "none" and "--redact" in gitleaks.command  # no network; secrets are masked in the report


def test_scanner_containers_are_locked_down():
    args = docker.scanner_args("n", "prd_1", docker.SCANNER_IMAGES["semgrep"], ["semgrep", "scan"], volumes={docker.TRIVY_CACHE_VOLUME: "/cache"})
    joined = " ".join(args)
    assert "--cap-drop ALL" in joined and "--cap-add" not in joined and "--security-opt no-new-privileges" in joined
    assert not any(a in args for a in ("--volume", "-v", "--privileged", "--publish", "--pid", "--ipc"))
    assert "type=volume,source=agnoguard-trivy-cache,target=/cache" in joined  # a Docker volume, never a host folder
    assert "--network none" in " ".join(docker.scanner_args("n", "p", "i", [], network="none"))
    assert "--network container:sb" in " ".join(docker.scanner_args("n", "p", "i", [], network="sb"))
    for image in docker.SCANNER_IMAGES.values():  # pinned: a version tag, never latest
        assert ":" in image and not image.endswith((":latest", ":stable"))


SEMGREP = json.dumps({"results": [
    {"check_id": "python.lang.security.audit.eval-detected.eval-detected", "path": "/src/app/main.py", "start": {"line": 7},
     "extra": {"severity": "ERROR", "message": "Detected use of eval().", "metadata": {"cwe": ["CWE-95"]}}},
    {"check_id": "x.y.weak-hash", "path": "/src/a.py", "start": {"line": 2}, "extra": {"severity": "WARNING", "message": "md5 is weak", "metadata": {}}},
]})  # fmt: skip
GITLEAKS = json.dumps([{"RuleID": "aws-access-token", "Description": "AWS access key", "File": "/src/config.py", "StartLine": 3, "Secret": "REDACTED", "Match": "KEY = REDACTED"}])
OSV = json.dumps({"results": [{"source": {"path": "/src/requirements.txt"}, "packages": [{
    "package": {"name": "django", "version": "2.2.0"},
    "vulnerabilities": [{"id": "GHSA-1", "aliases": ["CVE-2020-1"], "summary": "SQL injection", "database_specific": {"severity": "CRITICAL"},
                         "affected": [{"ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.2.28"}]}]}]}],
    "groups": [{"ids": ["GHSA-1"], "max_severity": "9.8"}]}]}]})  # fmt: skip
TRIVY = json.dumps({"Results": [
    {"Target": "requirements.txt", "Vulnerabilities": [{"VulnerabilityID": "CVE-2020-1", "PkgName": "django", "InstalledVersion": "2.2.0", "Severity": "CRITICAL", "Title": "SQL injection", "FixedVersion": "2.2.28"}]},
    {"Target": "Dockerfile", "Misconfigurations": [{"ID": "DS002", "Title": "Image user should not be root", "Severity": "HIGH", "Message": "Specify USER", "Resolution": "Add a USER line", "CauseMetadata": {"StartLine": 4}}]},
]})  # fmt: skip
ZAP = json.dumps({"site": [{"alerts": [
    {"pluginid": "10038", "name": "Content Security Policy Header Not Set", "riskcode": "2", "desc": "<p>CSP missing</p>", "solution": "<p>Set the header</p>",
     "instances": [{"uri": "http://localhost:3000/"}, {"uri": "http://localhost:3000/a"}]},
    {"pluginid": "10049", "name": "Storable Content", "riskcode": "0", "instances": []},
]}]})  # fmt: skip


def test_parsers():
    sg = P.parse_semgrep(SEMGREP)
    assert (sg[0].severity, sg[0].rule, sg[0].location, sg[0].detail) == ("high", "eval-detected", "app/main.py:7", "CWE-95")
    assert sg[1].severity == "medium"

    gl = P.parse_gitleaks(GITLEAKS)[0]
    assert (gl.kind, gl.severity, gl.location) == ("secret", "high", "config.py:3")
    assert "REDACTED" not in (gl.title + gl.detail + gl.fix)  # the matched text is never copied
    assert P.parse_gitleaks("") == []  # empty report = nothing found

    osv = P.parse_osv(OSV)[0]
    assert (osv.severity, osv.rule, osv.fix) == ("critical", "CVE-2020-1", "Upgrade django to 2.2.28 or later.")

    trivy = P.parse_trivy(TRIVY)
    assert [f.kind for f in trivy] == ["dependency", "config"] and trivy[1].location == "Dockerfile:4"

    zap = P.parse_zap(ZAP, "http://localhost:3000", "http://app.test")
    assert zap[0].location == "http://app.test/ (+1 more)" and zap[0].severity == "medium" and zap[1].severity == "info"
    assert "<p>" not in zap[0].detail and zap[0].fix == "Set the header"

    for parse in (P.parse_semgrep, P.parse_gitleaks, P.parse_osv, P.parse_trivy, P.parse_zap):
        assert parse("not json") is None  # unreadable report = error, never "nothing found"


def test_same_dependency_issue_from_two_tools_is_listed_once():
    both = P.parse_osv(OSV) + P.parse_trivy(TRIVY)
    deps = [f for f in P.dedupe(both) if f.kind == "dependency"]
    assert len(deps) == 1 and deps[0].tool == "osv-scanner"


def test_reports_are_scrubbed_before_they_are_stored():
    sem = json.dumps({"results": [{"check_id": "x", "path": "a.py", "extra": {"severity": "ERROR", "message": "m", "lines": 'KEY = "s3cr3t"', "metavars": {"$X": {"abstract_content": "s3cr3t"}}}}]})
    assert "s3cr3t" not in P.scrub_semgrep(sem) and P.parse_semgrep(P.scrub_semgrep(sem))[0].rule == "x"  # findings survive
    tri = json.dumps({"Results": [{"Target": "Dockerfile", "Misconfigurations": [{"ID": "DS002", "CauseMetadata": {"Code": {"Lines": [{"Content": "ENV TOKEN=s3cr3t"}]}}}]}]})
    assert "s3cr3t" not in P.scrub_trivy(tri)
    zap = json.dumps({"site": [{"alerts": [{"pluginid": "1", "name": "n", "riskcode": "1", "instances": [{"uri": "http://x/", "evidence": "Set-Cookie: sid=s3cr3t"}]}]}]})
    assert "s3cr3t" not in P.scrub_zap(zap) and P.parse_zap(P.scrub_zap(zap))[0].rule == "1"
    assert P.scrub_semgrep("not json") == "not json"


def _run(key: str, status: str, findings=None, detail: str = "") -> ScanRun:
    scan = next(s for s in scans(SecurityOptions.model_validate({})) if s.key == key)
    return ScanRun(scan, status, findings or [], detail)


def test_result_rules():
    runs = [
        _run("gitleaks", "ok", P.parse_gitleaks(GITLEAKS)),
        _run("semgrep", "ok", []),
        _run("osv-scanner", "skipped", detail="No dependency files were found."),
        _run("trivy", "error", detail="registry unreachable"),
    ]
    results, summary = to_results(runs, 100)
    by = {r.name: r for r in results}
    secret = next(r for r in results if r.code == "aws-access-token")
    assert (secret.status, secret.severity, secret.actual) == ("failed", "high", "config.py:3")
    assert by["Code: nothing found"].status == "passed"  # clean scan: passed
    assert next(r for r in results if r.code == "SEC-OSV").status == "skipped"  # nothing to scan: skipped, not passed
    broken = next(r for r in results if r.code == "SEC-TRIVY")
    assert broken.status == "error" and "not a pass" in broken.description  # could not run: never a pass
    assert (summary["high"], summary["findings"], summary["errors"], summary["passed"]) == (1, 1, 1, 1)
    assert [t["name"] for t in summary["tools"]] == ["gitleaks", "semgrep", "osv-scanner", "trivy"]


def test_findings_are_capped_and_sorted_by_severity():
    many = [P.Finding("semgrep", "code", "low", f"r{i}", f"t{i}") for i in range(30)] + [P.Finding("semgrep", "code", "critical", "boom", "worst")]
    results, summary = to_results([_run("semgrep", "ok", many)], 10)
    listed = [r for r in results if r.status == "failed"]
    assert len(listed) == 10 and listed[0].severity == "critical"
    more = next(r for r in results if r.status == "inconclusive")
    assert "21 more" in more.description and summary["findings"] == 31 and summary["critical"] == 1


def test_adapter_blocks_without_docker(monkeypatch, tmp_path):
    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not running"))
    ctx = RunContext("run_000000000000", "source code", {}, tmp_path, tmp_path, {}, lambda: False, product_id="prd_1")
    out = SecurityAdapter().run(ctx)
    assert out.status == "blocked" and out.results[0].status == "blocked"


# ── Real scans (Docker; the first run downloads the scanner images) ──────────
_TEST_AWS_ID = "AKIA" + "IOSFODNN7EXAMPLE"
_TEST_AWS_SECRET = "wJalrXUtnFEMI/K7MDENG" + "/bPxRfiCYEXAMPLEKEY"

VULNERABLE = {
    "requirements.txt": "django==2.2.0\nrequests==2.19.0\n",
    "app.py": "import subprocess, yaml\n\n\ndef run(cmd, doc):\n    subprocess.call(cmd, shell=True)\n    return eval(doc), yaml.load(doc)\n",
    "config.py": f'AWS_ACCESS_KEY_ID = "{_TEST_AWS_ID}"\nAWS_SECRET_ACCESS_KEY = "{_TEST_AWS_SECRET}"\n',
    "Dockerfile": "FROM python:3.12\nCOPY . /app\nCMD [\"python\", \"/app/app.py\"]\n",
}


def _docker_ready() -> bool:
    return docker.status()[0]


@pytest.mark.skipif(not _docker_ready(), reason="Docker not available")
def test_real_scan_finds_the_planted_problems(client, monkeypatch, tmp_path):
    from app.config import settings
    from tests.conftest import make_zip, mark_built, wait_ready, wait_run

    monkeypatch.setattr(settings, "auto_run_checks", False)
    r = client.post("/api/v1/products/zip", files={"file": ("vuln.zip", make_zip({f"proj/{k}": v for k, v in VULNERABLE.items()}), "application/zip")},
                    data={"name": "vuln", "checks": "security", "ownerEmail": "owner@example.com"})  # fmt: skip
    pid = r.json()["id"]
    wait_ready(client, pid)
    caps = {c["key"]: c for c in client.get(f"/api/v1/products/{pid}").json()["capabilities"]}
    assert caps["security"]["status"] == "needs-build"  # build first, then test
    mark_built(pid)
    caps = {c["key"]: c for c in client.get(f"/api/v1/products/{pid}").json()["capabilities"]}
    assert caps["security"]["status"] == "ready"  # once built, the source scan needs no live URL

    started = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "security", "options": {"maxSeconds": 900}})
    assert started.status_code == 201, started.text
    run = wait_run(client, started.json()["id"], timeout=1500)
    assert run["status"] == "completed", run
    results = run["results"]
    codes = {r["code"] for r in results if r["status"] == "failed"}
    assert "aws-access-token" in codes or any("aws" in (c or "") for c in codes)  # secret found
    assert any(r["status"] == "failed" and (r["actual"] or "").startswith("requirements.txt") for r in results)  # vulnerable dependency
    assert any(r["status"] == "failed" and (r["actual"] or "").startswith("app.py") for r in results)  # unsafe code
    assert run["summary"]["findings"] >= 3 and {t["name"] for t in run["summary"]["tools"]} == {"gitleaks", "semgrep", "osv-scanner", "trivy"}
    assert all(t["status"] == "ok" for t in run["summary"]["tools"]), run["summary"]["tools"]
    # The secret value is nowhere in the stored evidence or the results.
    stored = Path(__import__("app.testing.evidence", fromlist=["x"]).evidence_root()) / run["id"]
    blob = "".join(p.read_text(encoding="utf-8", errors="replace") for p in stored.glob("*") if p.is_file()) + json.dumps(results)
    assert _TEST_AWS_ID not in blob and _TEST_AWS_SECRET[:22] not in blob
    # No scanner container is left behind.
    time.sleep(1)
    assert not [c for c in docker.leftover_containers() if "sec-" in c]
    client.delete(f"/api/v1/products/{pid}")


@pytest.mark.skipif(not _docker_ready(), reason="Docker not available")
def test_real_web_scan_of_a_live_url(client, monkeypatch, no_spec_url):
    from app.config import settings
    from tests.conftest import make_zip, wait_ready, wait_run

    monkeypatch.setattr(settings, "auto_run_checks", False)
    r = client.post("/api/v1/products/zip", files={"file": ("w.zip", make_zip({"p/requirements.txt": "fastapi\n", "p/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}), "application/zip")},
                    data={"name": "web", "checks": "security", "ownerEmail": "owner@example.com"})  # fmt: skip
    pid = r.json()["id"]
    wait_ready(client, pid)
    # Nothing is tested before the app is built.
    refused = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "security", "options": {"web": True}})
    assert refused.status_code == 409 and "Build the app first" in refused.json()["detail"]
    client.put(f"/api/v1/products/{pid}/target", json={"url": no_spec_url, "environment": "staging", "authorized": True})
    started = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "security", "options": {"web": True, "webMinutes": 1, "secrets": False, "code": False, "dependencies": False, "config": False}})
    assert started.status_code == 201, started.text
    run = wait_run(client, started.json()["id"], timeout=600)
    assert run["status"] == "completed", run
    zap = next(t for t in run["summary"]["tools"] if t["name"] == "zap")
    assert zap["status"] == "ok", run["summary"]
    assert any(a["name"] == "zap.json" for a in run["artifacts"])
    client.delete(f"/api/v1/products/{pid}")

def test_security_check_starts_by_itself_and_is_blocked_without_docker(client, monkeypatch):
    from app.config import settings
    from tests.conftest import make_zip, wait_ready, wait_run

    monkeypatch.setattr(settings, "auto_run_checks", True)
    monkeypatch.setattr(settings, "auto_agent_workflow", False)  # the fixed-adapter autorun, not the agent workflow
    monkeypatch.setattr(settings, "auto_security_scan", True)
    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not running"))
    r = client.post("/api/v1/products/zip", files={"file": ("s.zip", make_zip({"p/main.py": "print(1)\n"}), "application/zip")},
                    data={"name": "auto-sec", "checks": "security", "ownerEmail": "owner@example.com"})  # fmt: skip
    pid = r.json()["id"]
    wait_ready(client, pid)
    deadline = time.time() + 20
    runs: list = []
    while time.time() < deadline and not runs:
        runs = client.get(f"/api/v1/products/{pid}/test-runs").json()["items"]
        time.sleep(0.3)
    assert runs and runs[0]["capability"] == "security" and runs[0]["options"]["web"] is False  # source only, nothing sent to any app
    run = wait_run(client, runs[0]["id"])
    assert run["status"] == "blocked" and run["results"][0]["status"] == "blocked"  # never a pass when nothing could run
    check = next(c for c in client.get(f"/api/v1/products/{pid}").json()["assessment"]["checks"] if c["key"] == "security")
    assert check["status"] == "blocked" and check["runId"] == run["id"]
    client.delete(f"/api/v1/products/{pid}")