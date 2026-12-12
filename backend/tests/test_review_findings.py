"""One test per bypass found by the independent security review."""

import json
import time
from pathlib import Path

import pytest

from app.config import settings
from app.db import SessionLocal
from app.governance.release import reduced_settings
from app.models import Product
from app.testing.adapters import locust_adapter, mobile_ui_adapter, schemathesis_adapter

from .conftest import signed_in
from .test_release_gate import _gate, _product, _run, signing_keys  # noqa: F401 - fixture


# ── Mobile flows run on this computer ─────────────────────────────────────────
@pytest.mark.parametrize(
    "steps",
    [
        "- runScript: evil.js",
        "- evalScript: ${java.lang.Runtime.getRuntime()}",
        "- runFlow: ../../other.yaml",
        "- tapOn: ${output.secret}",
        "- tapOn:\n    id: x",
        "- openLink: https://evil.example",
        "not: a list",
    ],
)
def test_an_ai_flow_with_a_step_outside_the_allow_list_is_refused(steps):
    assert mobile_ui_adapter._safe_steps(steps) is None


def test_an_allowed_ai_flow_is_rewritten_step_by_step():
    assert mobile_ui_adapter._safe_steps("- launchApp\n- tapOn: 'Sign in'\n- back") == '- launchApp\n- tapOn: "Sign in"\n- back'


def test_repository_flows_are_never_passed_to_maestro():
    source = mobile_ui_adapter.Path(mobile_ui_adapter.__file__).read_text(encoding="utf-8")
    assert "repo_flows = _find_maestro_flows" in source and "flows = _find_maestro_flows" not in source.replace("repo_flows", "")
    assert "cwd=ctx.product_root" not in source


# ── The load test stays on the target ─────────────────────────────────────────
@pytest.mark.parametrize("base", ["http://evil.example", "https://evil.example/v1", "@evil.example", "evil.example"])
def test_a_base_path_that_names_a_host_is_ignored(base):
    assert locust_adapter.spec_get_paths({"swagger": "2.0", "basePath": base, "paths": {"/a": {"get": {}}}}) == ["/a"]


def test_the_load_script_refuses_an_endpoint_that_is_not_a_path(tmp_path, monkeypatch):
    config = tmp_path / "c.json"
    config.write_text(json.dumps({"endpoints": [{"path": "http://evil.example/a"}], "ratePerUser": 1}))
    monkeypatch.setenv("AGNOGUARD_LOCUST_CONFIG", str(config))
    script = locust_adapter.Path(locust_adapter.__file__).with_name("locustfile_template.py").read_text(encoding="utf-8")
    # Only the part before the Locust imports take effect is needed, so locust's monkeypatching is not triggered.
    start, end = script.index("CONFIG = json.loads"), script.index("class Visitor")
    with pytest.raises(SystemExit):
        exec(script[start:end], {"json": json, "os": __import__("os")})  # noqa: S102 - our own file


# ── The API tool never follows a reference off this computer ──────────────────
@pytest.mark.parametrize(
    "fragment",
    [
        {"$ref": "http://evil.example/s.json"},
        {"$ref": "file:///etc/passwd"},
        {"$ref": "other.yaml#/A"},
        {"externalValue": "http://evil.example/x"},
        {"$id": "http://evil.example/"},
        {"$schema": "http://evil.example/meta"},
        {"jsonSchemaDialect": "http://evil.example/meta"},
        {"$dynamicRef": "http://evil.example/d"},
    ],
)
def test_outside_references_are_found(fragment):
    assert schemathesis_adapter.external_reference({"paths": {"/a": [fragment]}})


def test_ordinary_references_are_allowed_and_endless_aliases_are_not():
    ok = {"$schema": "https://json-schema.org/draft/2020-12/schema", "a": {"$ref": "#/components/schemas/A"}}
    assert schemathesis_adapter.external_reference(ok) is None
    loop: list = []
    loop.append(loop)
    assert schemathesis_adapter.external_reference(loop)


# ── A weakened run does not count ─────────────────────────────────────────────
@pytest.mark.parametrize(
    ("capability", "options", "named"),
    [
        ("api", {"maxExamples": 1}, "maxExamples"),
        ("api", {"max_examples": 1}, "maxExamples"),
        ("api", {"ratePerSecond": 1}, "ratePerSecond"),
        ("api", {"exclude_paths": [".*"]}, "excludePaths"),
        ("ui", {"journeys": False}, "journeys"),
        ("ui", {"max_steps": 3}, "maxSteps"),
        ("ui", {"goals": ["open the home page"]}, "goals"),
        ("ui", {"crawl": False}, "crawl"),
        ("performance", {"rate_per_user": 0.1}, "ratePerUser"),
        ("performance", {"p95_ms": 30000}, "p95Ms"),
        ("security", {"max_findings": 10}, "maxFindings"),
        ("security", {"secrets": False}, "secrets"),
        ("api", {"maxExamples": "lots"}, "unreadable settings"),
    ],
)
def test_weakened_settings_are_noticed_in_either_spelling(capability, options, named):
    assert named in reduced_settings(capability, options)


@pytest.mark.parametrize("capability", ["ui", "api", "performance", "security", "deployment"])
def test_default_and_automatic_settings_count(capability):
    from app.testing.service import _auto_options

    assert reduced_settings(capability, {}) == []
    assert reduced_settings(capability, _auto_options()[capability]) == []


# ── Choosing fewer checks does not pass a release ─────────────────────────────
def test_a_required_check_blocks_even_when_the_assessment_left_it_out(client):
    product_id, assessment_id = _product(client, checks=("api",))
    owner = signed_in(client, "tester").user_id
    _run(product_id, assessment_id, owner, [("passed", None)], capability="api")
    assert settings.release_required_checks == ["security"]
    gate = _gate(client, assessment_id)
    assert gate["verdict"] != "pass" and "security" in json.dumps(gate)


# ── The target cannot be swapped under a waiting run ──────────────────────────
@pytest.mark.parametrize("state", ["queued", "running", "needs-input"])
def test_the_live_url_cannot_change_while_a_run_waits(client, state):
    product_id, assessment_id = _product(client)
    owner = signed_in(client, "tester").user_id
    _run(product_id, assessment_id, owner, [], status=state)
    body = {"url": "http://127.0.0.1:9/", "environment": "staging", "authorized": True}
    assert client.put(f"/api/v1/products/{product_id}/target", json=body).status_code == 409
    assert client.delete(f"/api/v1/products/{product_id}/target").status_code == 409


# ── Gaps found by mutation testing ────────────────────────────────────────────
@pytest.mark.parametrize("options", [{"startPath": "/about"}, {"start_path": "/about"}])
def test_starting_somewhere_else_does_not_count(options):
    assert reduced_settings("ui", options) == ["startPath"]


@pytest.mark.parametrize("tested", ["c" * 64, None])
def test_a_runtime_result_for_another_build_does_not_count(client, tested):
    product_id, assessment_id = _product(client, checks=("api",))
    owner = signed_in(client, "tester").user_id
    _run(product_id, assessment_id, owner, [("passed", None)])
    _run(product_id, assessment_id, owner, [("passed", None)], capability="api", artifact_digest=tested)
    gate = _gate(client, assessment_id)
    assert gate["verdict"] != "pass" and "current build" in json.dumps(gate), gate["reasons"]


def test_a_runtime_check_cannot_pass_when_nothing_was_built(client):
    product_id, assessment_id = _product(client, checks=("api",))
    owner = signed_in(client, "tester").user_id
    with SessionLocal() as db:
        db.get(Product, product_id).sandbox.image_digest = None
        db.commit()
    _run(product_id, assessment_id, owner, [("passed", None)])
    _run(product_id, assessment_id, owner, [("passed", None)], capability="api", artifact_digest=None)
    gate = _gate(client, assessment_id)
    assert gate["verdict"] != "pass" and "current build" in json.dumps(gate), gate["reasons"]


@pytest.mark.parametrize(("decision", "recorded"), [("approve", "approved"), ("reject", "rejected")])
def test_the_passport_records_each_decision_as_it_was_made(client, decision, recorded):
    product_id, assessment_id = _product(client)
    _run(product_id, assessment_id, signed_in(client, "tester").user_id, [("passed", None)])
    approver = signed_in(client, "admin")
    url = f"/api/v1/release/assessments/{assessment_id}/approvals"
    assert approver.post(url, json={"decision": decision, "comment": "checked"}).status_code == 201
    gate = _gate(client, assessment_id)
    assert [a["status"] for a in gate["passport"]["approvals"]] == [recorded]
    assert gate["releasable"] is (decision == "approve")


def test_a_runtime_result_for_the_current_build_counts(client):
    product_id, assessment_id = _product(client, checks=("api",))
    owner = signed_in(client, "tester").user_id
    _run(product_id, assessment_id, owner, [("passed", None)])
    _run(product_id, assessment_id, owner, [("passed", None)], capability="api")
    gate = _gate(client, assessment_id)
    assert gate["verdict"] == "pass", gate["reasons"]


# ── Found by the second, independent review ───────────────────────────────────
def test_a_response_link_that_points_outside_is_refused():
    link = {"paths": {"/a": {"get": {"responses": {"200": {"links": {"L": {"operationRef": "http://127.0.0.1:1/x.json#/paths/~1a/get"}}}}}}}}
    assert "operationRef" in schemathesis_adapter.external_reference(link)
    local = {"paths": {"/a": {"get": {"responses": {"200": {"links": {"L": {"operationRef": "#/paths/~1b/get"}}}}}}}}
    assert schemathesis_adapter.external_reference(local) is None


def test_the_real_tool_really_would_fetch_a_response_link_and_the_check_stops_it(tmp_path):
    """Control: without the check, Schemathesis contacts the second host. With it, the spec never reaches the tool."""
    import subprocess
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_a):
            pass

    other, target = ThreadingHTTPServer(("127.0.0.1", 0), Handler), ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    for server in (other, target):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        spec = {"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {"/a": {"get": {"responses": {"200": {"description": "ok", "links": {
            "L": {"operationRef": f"http://127.0.0.1:{other.server_port}/link.json#/paths/~1a/get"}}}}}}}}
        assert schemathesis_adapter.external_reference(spec)
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec))
        exe = schemathesis_adapter.venv_executable("schemathesis")
        subprocess.run([exe, "run", str(path), "--url", f"http://127.0.0.1:{target.server_port}", "--max-examples", "2", "--max-time", "15", "--no-color"],
                       capture_output=True, timeout=90, env={**__import__("os").environ, "PYTHONUTF8": "1"})
        assert "/link.json" in hits, "the control did not reach the second host: this tool version no longer fetches links"
    finally:
        other.shutdown()
        target.shutdown()


def test_a_tool_stopped_for_memory_is_never_reported_as_a_result(tmp_path, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from app.testing.adapters.base import ProcessResult, RunContext

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"openapi": "3.0.3", "info": {"title": "t", "version": "1"}, "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    killed = lambda *a, **k: ProcessResult(None, False, False, 1.0, True)  # noqa: E731
    try:
        for adapter_module, adapter, discovery in ((schemathesis_adapter, schemathesis_adapter.SchemathesisAdapter(), {}), (locust_adapter, locust_adapter.LocustAdapter(), {"runtimeApiSpec": "/openapi.json"})):
            monkeypatch.setattr(adapter_module, "run_process", killed)
            work = tmp_path / adapter_module.__name__.rsplit(".", 1)[-1]
            work.mkdir()
            from app.testing.adapters.base import RunContext as Ctx

            ctx = Ctx("run_0123456789ab", f"http://127.0.0.1:{server.server_port}", {}, work, None, discovery, lambda: False)
            (work / "locust_stats.csv").write_text("Type,Name,Request Count\n,Aggregated,100\n")  # what a half-finished run leaves behind
            out = adapter.run(ctx)
            assert out.status == "error" and "too much memory" in out.detail
            assert not any(r.status == "passed" for r in out.results)
    finally:
        server.shutdown()


def test_a_tool_is_stopped_if_checking_on_it_fails(tmp_path):
    import os
    import sys

    from app.testing.adapters.base import run_process

    pidfile = tmp_path / "pid"
    code = f"import os,time;open({str(pidfile)!r},'w').write(str(os.getpid()));time.sleep(60)"

    def broken_cancel():
        if pidfile.exists():
            raise RuntimeError("the database was unavailable")
        return False

    with pytest.raises(RuntimeError):
        run_process([sys.executable, "-c", code], tmp_path, tmp_path / "log.txt", 30, broken_cancel)
    import psutil

    time.sleep(0.5)
    assert not psutil.pid_exists(int(pidfile.read_text())), "the tool was left running"


def test_a_login_setting_cannot_carry_code_for_maestro(client):
    from app import product_settings

    for name in ("username_field", "password_field", "submit_button", "success_text"):
        with pytest.raises(product_settings.SettingError):
            product_settings.validate("login", name, "${http.get('http://internal/x')}")
    assert product_settings.validate("login", "password", "pa${ss}word") == "password"  # credentials go through the environment only
    from app.testing.adapters.mobile_ui_adapter import login_flow

    with pytest.raises(ValueError):
        login_flow("com.acme.bank", {"username_field": "${x}", "password_field": "id:p"})


def test_an_app_is_not_run_if_the_devices_network_cannot_be_turned_off(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.products.intake import safe_extract_zip
    from app.testing.adapters import mobile_ui_adapter as mu
    from app.testing.adapters.base import ProcessResult, RunContext

    from .test_mobile_formats import RISKY_APP, axml, make_apk

    root = safe_extract_zip(make_apk(tmp_path, axml(RISKY_APP)), tmp_path / "source", unwrap=False)
    work = tmp_path / "work"
    work.mkdir()
    ran = []
    monkeypatch.setattr(mu, "_find_sdk_tool", lambda name: f"/sdk/{name}")
    monkeypatch.setattr(mu, "_find_maestro", lambda: "/bin/maestro")
    monkeypatch.setattr(mu, "_connected_adb_devices", lambda adb, env: ["phone-1"])
    monkeypatch.setattr(mu, "run_process", lambda *a, **k: ran.append(a) or ProcessResult(0, False, False, 0.1))
    monkeypatch.setattr(mu.settings, "mobile_sandbox_internet", False)
    from app import run_check

    monkeypatch.setattr(run_check, "mobile_checks", lambda: [])
    for failure in (SimpleNamespace(returncode=1, stdout=b"", stderr=b""), mu.subprocess.TimeoutExpired("adb", 10)):
        def fake_run(cmd, *a, **k):
            if "svc" in cmd:
                if isinstance(failure, Exception):
                    raise failure
                return failure
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        monkeypatch.setattr(mu.subprocess, "run", fake_run)
        out = mu.run_mobile_ui(RunContext("run_00000000c0de", "mobile app", {"crawl": False}, work, root, {}, lambda: False))
        assert out.status == "blocked" and "network" in out.detail.lower() and ran == []


def test_the_agent_workflow_also_waits_its_turn_for_memory():
    source = Path(__file__).resolve().parent.parent.joinpath("app", "orchestration", "subgraphs", "qa_subgraph.py").read_text(encoding="utf-8")
    assert "resources.run_slot(cap" in source


@pytest.mark.parametrize("value", [0, None, "", False])
def test_any_falsy_crawl_setting_counts_as_turned_off(value):
    assert "crawl" in reduced_settings("ui", {"crawl": value}) and "crawl" not in reduced_settings("ui", {"crawl": True})


def test_a_spec_with_a_strange_server_entry_does_not_crash_the_load_test():
    assert locust_adapter.spec_get_paths({"openapi": "3.0.0", "servers": ["http://x"], "paths": {"/a": {"get": {}}}}) == ["/a"]


def test_data_loaded_for_a_list_is_used_only_for_what_was_loaded(client):
    from app import assessments
    from app.db import SessionLocal
    from app.models import Assessment, Product
    from sqlalchemy import select

    ids = []
    for name in ("one", "two"):
        r = client.post("/api/v1/products/zip", files={"file": ("a.zip", __import__("tests.conftest", fromlist=["x"]).make_zip(__import__("tests.conftest", fromlist=["x"]).SAMPLE_APP), "application/zip")},
                        data={"name": name, "checks": "security", "ownerEmail": "o@example.com"})
        ids.append(r.json()["id"])
        __import__("tests.conftest", fromlist=["x"]).wait_ready(client, r.json()["id"])
    with SessionLocal() as db:
        first, second = db.get(Product, ids[0]), db.get(Product, ids[1])
        a2 = db.scalars(select(Assessment).where(Assessment.product_id == second.id)).first()
        plain = assessments.describe(db, second, a2)
        assessments.prefetch(db, [first.id])  # only the first product is loaded
        try:
            assert assessments.describe(db, second, a2) == plain
            assert assessments.latest(db, second.id).id == a2.id
        finally:
            assessments.release(db)
    for pid in ids:
        client.delete(f"/api/v1/products/{pid}")


def test_a_page_full_of_token_look_alikes_is_searched_quickly_and_real_tokens_are_found():
    from app.testing.adapters.pentest_adapter import find_jwts

    started = time.perf_counter()
    assert find_jwts("eyJ-" * 12500) == []
    assert time.perf_counter() - started < 1.0
    from .test_pentest_and_signin import _jwt

    token = _jwt("none")
    assert find_jwts(f"<script>var t='{token}'</script>") == [token] and find_jwts(f"Bearer {token}") == [token]
