"""Tests for AgnoGuard's OWASP MASVS / MASTG / API Top 10 mobile security capabilities."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from app.config import settings
from app.testing.adapters import api_security, mobile_runtime_security, mobile_security, mobsf_adapter
from app.testing.adapters.base import RunContext


def _ctx(root: Path, work: Path) -> RunContext:
    return RunContext(
        run_id="run_0011223344bb",
        target_url="mobile app",
        options={},
        work_dir=work,
        product_root=root,
        discovery={"applicationType": "mobile-app", "frameworks": ["Android"]},
        should_cancel=lambda: False,
    )


def test_mobile_security_checks_manifest_nsc_deeplinks_and_webview(tmp_path: Path):
    root = tmp_path / "app"
    res_xml = root / "app" / "src" / "main" / "res" / "xml"
    java_dir = root / "app" / "src" / "main" / "java" / "com" / "demo"
    res_xml.mkdir(parents=True)
    java_dir.mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()

    (root / "app" / "src" / "main" / "AndroidManifest.xml").write_text(
        """<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.demo.bank">
            <application android:debuggable="true" android:allowBackup="true">
                <activity android:name=".MainActivity" android:exported="true">
                    <intent-filter>
                        <action android:name="android.intent.action.MAIN"/>
                        <category android:name="android.intent.category.LAUNCHER"/>
                    </intent-filter>
                </activity>
                <activity android:name=".DeepLinkActivity" android:exported="true">
                    <intent-filter>
                        <action android:name="android.intent.action.VIEW"/>
                        <data android:scheme="demobank"/>
                    </intent-filter>
                </activity>
            </application>
        </manifest>""",
        encoding="utf-8",
    )
    (res_xml / "network_security_config.xml").write_text(
        """<network-security-config>
            <base-config cleartextTrafficPermitted="true">
                <trust-anchors><certificates src="user"/></trust-anchors>
            </base-config>
        </network-security-config>""",
        encoding="utf-8",
    )
    (java_dir / "WebScreen.kt").write_text(
        """class WebScreen {
            fun init(w: WebView) {
                w.settings.setJavaScriptEnabled(true)
                w.addJavascriptInterface(Bridge(), "Android")
            }
        }""",
        encoding="utf-8",
    )

    results, _art = mobile_security.scan_mobile(_ctx(root, work))
    codes = {r.code: r for r in results}

    assert "MOBILE-DEBUGGABLE" in codes
    assert codes["MOBILE-DEBUGGABLE"].standard_ref == "MASVS-RESILIENCE-4"
    assert codes["MOBILE-DEBUGGABLE"].validation_status == "verified"

    assert "MOBILE-BACKUP" in codes
    assert codes["MOBILE-BACKUP"].standard_ref == "MASVS-STORAGE-1"

    assert "MOBILE-DEEPLINK" in codes
    assert codes["MOBILE-DEEPLINK"].standard_ref == "MASVS-PLATFORM-3"

    assert "MOBILE-NSC-CLEARTEXT" in codes
    assert codes["MOBILE-NSC-CLEARTEXT"].standard_ref == "MASVS-NETWORK-1"

    assert "MOBILE-NSC-USERCA" in codes
    assert codes["MOBILE-NSC-USERCA"].standard_ref == "MASVS-NETWORK-2"

    assert "MOBILE-WEBVIEW-JS" in codes
    assert codes["MOBILE-WEBVIEW-JS"].standard_ref == "MASVS-PLATFORM-2"
    assert codes["MOBILE-WEBVIEW-JS"].validation_status == "potential"


def test_mobsf_adapter_skipped_when_unconfigured_and_parses_when_mocked(tmp_path: Path, monkeypatch):
    root = tmp_path / "src"
    root.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    (tmp_path / "artifact.apk").write_bytes(b"PK\x03\x04fake-apk")

    monkeypatch.setattr(settings, "mobsf_url", "")
    monkeypatch.setattr(settings, "mobsf_api_key", None)
    res_skip, _ = mobsf_adapter.scan_apk_with_mobsf(_ctx(root, work))
    assert len(res_skip) == 1
    assert res_skip[0].status == "skipped"
    assert res_skip[0].validation_status == "not_tested"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/upload":
            return httpx.Response(200, json={"hash": "abc123", "scan_type": "apk", "file_name": "artifact.apk"})
        if request.url.path == "/api/v1/scan":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/api/v1/report_json":
            return httpx.Response(
                200,
                json={
                    "manifest_analysis": {
                        "manifest_findings": [
                            {"severity": "high", "title": "Exported Activity", "description": "Activity is exported"}
                        ]
                    },
                    "code_analysis": {
                        "findings": {
                            "android_insecure_random": {
                                "metadata": {"severity": "warning", "description": "Uses java.util.Random", "masvs": "MASVS-CRYPTO-1"}
                            }
                        }
                    },
                },
            )
        return httpx.Response(404)

    monkeypatch.setattr(settings, "mobsf_url", "http://mobsf.local:8000")
    from pydantic import SecretStr
    monkeypatch.setattr(settings, "mobsf_api_key", SecretStr("test-mobsf-key"))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res_ok, _ = mobsf_adapter.scan_apk_with_mobsf(_ctx(root, work), client=client)

    assert len(res_ok) == 2
    assert res_ok[0].code == "MOBSF-MANIFEST"
    assert res_ok[0].validation_status == "potential"
    assert res_ok[1].standard_ref == "MASVS-CRYPTO-1"


def test_runtime_logcat_storage_and_network_checks():
    log_res = mobile_runtime_security.inspect_logcat_output(
        "I/Auth: Authorization: Bearer super_secret_token_12345\nD/Login: password=MySecretPass123",
        "com.demo.shop",
    )
    assert len(log_res) == 1
    assert log_res[0].status == "failed"
    assert log_res[0].code == "MOBILE-LOGCAT-LEAK"
    assert log_res[0].standard_ref == "MASVS-STORAGE-2"
    assert "super_secret_token_12345" not in (log_res[0].actual or "")

    storage_res = mobile_runtime_security.inspect_storage_files(
        {"shared_prefs/auth.xml": '<map><string name="access_token">tok_99887766</string></map>'},
        "com.demo.shop",
    )
    assert len(storage_res) == 1
    assert storage_res[0].code == "MOBILE-STORAGE-PLAINTEXT"
    assert storage_res[0].standard_ref == "MASVS-STORAGE-1"

    net_res = mobile_runtime_security.inspect_network_traffic(
        [{"url": "http://api.demo.com/v1/profile?api_key=secret123"}]
    )
    assert {r.code for r in net_res} == {"MOBILE-NET-CLEARTEXT", "MOBILE-NET-TOKEN-URL"}


def test_api_bola_and_auth_checks():
    def vulnerable_handler(request: httpx.Request) -> httpx.Response:
        if "Authorization" not in request.headers:
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(200, json={"orderId": "200", "owner": "user_b_email@example.com"})

    with httpx.Client(transport=httpx.MockTransport(vulnerable_handler)) as client:
        res = api_security.run_bola_and_auth_checks(
            client,
            "https://api.example.com",
            "/api/orders/{id}",
            user_a_token="token_user_a",
            user_b_id="200",
            user_b_marker="user_b_email@example.com",
        )

    assert len(res) == 2
    assert res[0].status == "passed"
    assert res[0].standard_ref == "OWASP-API2:2023"
    assert res[1].status == "failed"
    assert res[1].code == "OWASP-API1-BOLA"
    assert res[1].validation_status == "verified"

    def secure_handler(request: httpx.Request) -> httpx.Response:
        if "Authorization" not in request.headers:
            return httpx.Response(401)
        return httpx.Response(403, json={"error": "forbidden"})

    with httpx.Client(transport=httpx.MockTransport(secure_handler)) as client:
        res_ok = api_security.run_bola_and_auth_checks(
            client,
            "https://api.example.com",
            "/api/orders/{id}",
            user_a_token="token_user_a",
            user_b_id="200",
        )
    assert all(r.status == "passed" for r in res_ok)


def test_frontend_only_capabilities_marks_api_unavailable(tmp_path: Path):
    from types import SimpleNamespace
    from app.products import service as product_service

    src = tmp_path / "src"
    src.mkdir()
    product = SimpleNamespace(
        status="ready",
        source_root=str(src),
        source_type="zip",
        target_url="http://127.0.0.1:4173",
        target_environment="sandbox",
        target_authorized_at=None,
        sandbox=SimpleNamespace(status="running", url="http://127.0.0.1:4173"),
        discovery={
            "applicationType": "web",
            "hasFrontend": True,
            "hasBackend": False,
            "architectureScope": "frontend-only",
            "apiSpecs": [],
        },
    )
    caps = {c["key"]: c for c in product_service.capabilities(product)}
    assert caps["ui"]["status"] == "ready"
    assert caps["security"]["status"] == "ready"
    assert caps["api"]["status"] == "unavailable"
    assert "Frontend-only" in (caps["api"]["reason"] or "")


def test_gitleaks_parser_preserves_distinct_columns_and_caps_bundle_spam():
    from app.testing.adapters import security_parsers as P

    bundle_hits = [
        {
            "RuleID": "generic-api-key",
            "Description": "Detected a Generic API Key",
            "File": "/src/assets/public/assets/index-Cphv-DqX.js",
            "StartLine": 10,
            "StartColumn": 100 + i * 20,
            "Match": "key:`REDACTED`",
        }
        for i in range(12)
    ]
    real_hits = [
        {
            "RuleID": "aws-access-token",
            "Description": "AWS Access Key",
            "File": "/src/config/env.ts",
            "StartLine": 1,
            "StartColumn": 10,
            "Match": "AKIA...",
        },
        {
            "RuleID": "github-pat",
            "Description": "GitHub PAT",
            "File": "/src/config/env.ts",
            "StartLine": 1,
            "StartColumn": 60,
            "Match": "ghp_...",
        },
    ]
    parsed = P.dedupe(P.parse_gitleaks(json.dumps(bundle_hits + real_hits)) or [])
    locs = [f.location for f in parsed]
    # Bundle spam capped at 5 per (file, rule), and both same-line distinct secrets in env.ts preserved
    assert sum(1 for l in locs if "index-Cphv-DqX.js" in l) == 5
    assert "config/env.ts:1:10" in locs
    assert "config/env.ts:1:60" in locs


def test_crawler_predicts_phone_login_fields_instead_of_email_password(monkeypatch):
    import sys
    import types
    from app.testing import needs_input

    if "playwright" not in sys.modules:
        pw_mod = types.ModuleType("playwright")
        pw_sync = types.ModuleType("playwright.sync_api")
        pw_sync.Error = Exception
        pw_sync.sync_playwright = None
        monkeypatch.setitem(sys.modules, "playwright", pw_mod)
        monkeypatch.setitem(sys.modules, "playwright.sync_api", pw_sync)

    from app.testing.adapters.ui_crawler import classify_wall

    rules = needs_input.crawler_rules()
    wall = classify_wall(
        found={"login": False, "signin": True, "phone-login": True, "_links": 2},
        status=200,
        requested="/dashboard",
        final="/auth",
        text="Sign in with your mobile number to receive an OTP",
        rules=rules,
    )
    assert wall is not None
    assert wall["kind"] == "phone-login"
    need = needs_input.need_from_crawler(wall)
    assert need is not None
    assert need["kind"] == "phone-login"
    assert [f["name"] for f in need["fields"]] == ["phone"]


def test_ai_and_dom_fallback_analyze_ui_for_manual_input(monkeypatch):
    from app.testing import needs_input

    ui_ctx = {
        "headings": ["Employee Portal Sign In"],
        "inputs": [
            {"type": "text", "name": "company_code", "placeholder": "Company Code", "labelText": "Company Code"},
            {"type": "tel", "name": "mobile", "placeholder": "Enter mobile number", "labelText": "Mobile Number"},
        ],
        "buttons": ["Send OTP"],
        "pageText": "Employee Portal Sign In Company Code Mobile Number Send OTP",
    }

    # 1. Offline / no AI key: DOM-aware fallback infers exact fields from uiContext
    monkeypatch.setattr(needs_input.ai_settings, "get_api_key", lambda: "")
    need_offline = needs_input.need_from_crawler({"kind": "login", "path": "/portal", "uiContext": ui_ctx})
    assert need_offline is not None
    assert [f["name"] for f in need_offline["fields"]] == ["company_code", "phone"]
    assert need_offline["fields"][1]["label"] == "Mobile number"

    # 2. With AI configured: AI analyzes UI and returns tailored questions & secret flags
    monkeypatch.setattr(needs_input.ai_settings, "get_api_key", lambda: "test-key")
    monkeypatch.setattr(
        needs_input.ai_client,
        "chat",
        lambda *_a, **_kw: (
            json.dumps(
                {
                    "label": "Employee Portal Login",
                    "reason": "The screen asks for your Company Code and Mobile Number to send an OTP.",
                    "fields": [
                        {"name": "company_code", "label": "What is your Company Code?", "secret": False},
                        {"name": "phone", "label": "What is your Mobile Number?", "secret": False},
                        {"name": "pin", "label": "Enter your 4-digit PIN", "secret": False},
                    ],
                }
            ),
            "mock-model",
        ),
    )
    need_ai = needs_input.need_from_crawler({"kind": "login", "path": "/portal", "uiContext": ui_ctx})
    assert need_ai is not None
    assert need_ai["label"] == "Employee Portal Login"
    assert [f["name"] for f in need_ai["fields"]] == ["company_code", "phone", "pin"]
    assert need_ai["fields"][2]["secret"] is True  # enforced by safety hint even if AI said false


def test_dehardcoded_oidc_llm_providers_and_deployment_settings(monkeypatch):
    import pytest
    from pydantic import SecretStr
    from app.iam.oidc import OIDCProvider
    from app.intelligence.model_provider import OllamaProvider, VLLMProvider
    from app.deployments.planner import DeploymentPlanningAgent

    # 1. OIDCProvider has no hardcoded client_secret and raises if unconfigured
    monkeypatch.setattr(settings, "oidc_client_secret", None)
    monkeypatch.setattr(settings, "oidc_issuer_url", "")
    monkeypatch.setattr(settings, "oidc_client_id", "")
    provider_unconf = OIDCProvider()
    assert provider_unconf.client_secret == ""
    with pytest.raises(ValueError, match="AGNOGUARD_OIDC_CLIENT_SECRET"):
        provider_unconf.generate_token_pair("u1", "u1@example.com", "User", ["admin"])

    monkeypatch.setattr(settings, "oidc_issuer_url", "https://auth.example.com/realms/prod")
    monkeypatch.setattr(settings, "oidc_client_id", "prod-client")
    monkeypatch.setattr(settings, "oidc_client_secret", SecretStr("env-configured-secret-key-123456"))
    provider_conf = OIDCProvider()
    tokens = provider_conf.generate_token_pair("u1", "u1@example.com", "User", ["admin"])
    ok, claims, _msg = provider_conf.validate_access_token(tokens["access_token"])
    assert ok is True
    assert claims is not None and claims.iss == "https://auth.example.com/realms/prod"

    # 2. OllamaProvider & VLLMProvider honor settings
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.internal:11434")
    monkeypatch.setattr(settings, "vllm_base_url", "http://vllm.internal:8000/v1")
    monkeypatch.setattr(settings, "ai_model", "custom-model:latest")
    ol = OllamaProvider()
    vl = VLLMProvider()
    assert ol.base_url == "http://ollama.internal:11434"
    assert ol.model == "custom-model:latest"
    assert vl.base_url == "http://vllm.internal:8000/v1"
    assert vl.model == "custom-model:latest"

    # 3. Deployment strategies honor settings.deployment_host and settings.default_app_port
    from types import SimpleNamespace
    from app.deployments.strategies import RollingStrategy

    seen_urls: list[str] = []

    class _FakeMonitor:
        def check_http_endpoint(self, url: str):
            seen_urls.append(url)
            return {"ok": True}

        def check_container_health(self, _cid: str):
            return {"ok": True}

        def check_system_metrics(self):
            return {"ok": True}

        def check_application_logs(self, _logs):
            return {"ok": True}

        def correlate_health_evidence(self, _checks):
            return True, "ok"

    monkeypatch.setattr(settings, "deployment_host", "10.20.30.40")
    monkeypatch.setattr(settings, "default_app_port", 9090)
    plan = SimpleNamespace(product_name="Demo", assessment_id="assess_12345678")
    RollingStrategy(_FakeMonitor()).execute(plan)
    assert seen_urls == ["http://10.20.30.40:9090"]
