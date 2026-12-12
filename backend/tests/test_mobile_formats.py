"""Mobile packages in their real formats: compiled (binary XML) APK manifests, IPA layout,
app-bundle (protobuf) manifests, APK signing schemes, and the Maestro flow the AI writes."""

import plistlib
import struct
import zipfile
from pathlib import Path

import pytest

from app.products import mobile
from app.products.discovery import analyze
from app.products.intake import safe_extract_zip
from app.testing.adapters import android_manifest, deployment_adapter, mobile_security, mobile_ui_adapter
from app.testing.adapters.base import RunContext

ANDROID_NS = "http://schemas.android.com/apk/res/android"
_BOOL, _STRING = 0x12, 0x03
RES_ID = {"debuggable": 0x0101000F, "exported": 0x01010010, "name": 0x01010003, "permission": 0x01010006, "allowBackup": 0x01010280, "usesCleartextTraffic": 0x010104EC}


def axml(tree, hide_attr_names: bool = False) -> bytes:
    """Encode (tag, {attr: value}, [children]) as Android binary XML, the format inside an APK.

    Strings go in a UTF-16 pool; booleans are typed ints (no "true" text anywhere). With
    hide_attr_names the attribute names are empty and only the resource-id map names them,
    as in shrunk/obfuscated APKs.
    """
    attr_names: list[str] = []
    strings: list[str] = []

    def walk(node):
        tag, attrs, children = node
        for k in attrs:
            if k not in attr_names:
                attr_names.append(k)
        for c in children:
            walk(c)

    walk(tree)
    # Attribute names first, so the resource map lines up with them.
    # Only android:* attributes have resource ids; `package` keeps its name even when shrunk.
    strings += ["" if hide_attr_names and k in RES_ID else k for k in attr_names]
    hidden = {k: i for i, k in enumerate(attr_names)}

    def idx(s: str) -> int:
        if s not in strings:
            strings.append(s)
        return strings.index(s)

    ns_i = idx(ANDROID_NS)
    body = b""

    def element(node):
        nonlocal body
        tag, attrs, children = node
        recs = b""
        for k, v in attrs.items():
            name_i = hidden[k]
            if isinstance(v, bool):
                recs += struct.pack("<IIIHBBI", ns_i, name_i, 0xFFFFFFFF, 8, 0, _BOOL, 0xFFFFFFFF if v else 0)
            else:
                s = idx(str(v))
                recs += struct.pack("<IIIHBBI", ns_i, name_i, s, 8, 0, _STRING, s)
        ext = struct.pack("<IIHHHHHH", 0xFFFFFFFF, idx(tag), 20, 20, len(attrs), 0, 0, 0)
        body += struct.pack("<HHIII", 0x0102, 16, 16 + len(ext) + len(recs), 1, 0xFFFFFFFF) + ext + recs
        for c in children:
            element(c)
        body += struct.pack("<HHIII", 0x0103, 16, 24, 1, 0xFFFFFFFF) + struct.pack("<II", 0xFFFFFFFF, idx(tag))

    element(tree)
    data = b""
    offsets = []
    for s in strings:
        offsets.append(len(data))
        data += struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\0\0"
    data += b"\0" * (-len(data) % 4)
    pool_header = 28
    pool = struct.pack("<HHIIIIII", 0x0001, pool_header, pool_header + 4 * len(strings) + len(data), len(strings), 0, 0, pool_header + 4 * len(strings), 0)
    pool += struct.pack(f"<{len(strings)}I", *offsets) + data
    ids = [RES_ID.get(k, 0) for k in attr_names]
    res_map = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(ids)) + struct.pack(f"<{len(ids)}I", *ids)
    chunks = pool + res_map + body
    return struct.pack("<HHI", 0x0003, 8, 8 + len(chunks)) + chunks


LAUNCHER = ("intent-filter", {}, [("action", {"name": "android.intent.action.MAIN"}, []), ("category", {"name": "android.intent.category.LAUNCHER"}, [])])
RISKY_APP = (
    "manifest", {"package": "com.acme.bank"}, [
        *[("uses-permission", {"name": f"android.permission.{p}"}, []) for p in ("INTERNET", "READ_SMS", "READ_CONTACTS", "CAMERA", "ACCESS_FINE_LOCATION")],
        ("application", {"debuggable": True, "usesCleartextTraffic": True, "allowBackup": False}, [
            ("activity", {"name": ".Main", "exported": True}, [LAUNCHER]),
            ("activity", {"name": ".Transfer", "exported": True}, []),
            ("receiver", {"name": ".Sync", "exported": True, "permission": "com.acme.SIGNED"}, []),
            ("service", {"name": ".Private", "exported": False}, []),
        ]),
    ],
)  # fmt: skip


def ctx_for(root: Path, discovery=None, run="run_00000000c0de") -> RunContext:
    return RunContext(run_id=run, target_url="mobile app", options={}, work_dir=root.parent, product_root=root, discovery=discovery or {}, should_cancel=lambda: False)


def make_apk(tmp: Path, manifest: bytes, extra: dict[str, bytes] | None = None) -> Path:
    apk = tmp / "artifact.apk"
    with zipfile.ZipFile(apk, "w") as z:
        z.writestr("AndroidManifest.xml", manifest)
        z.writestr("classes.dex", b"dex\n035\0")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return apk


# ── Binary manifests ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("hide", [False, True])
def test_a_compiled_manifest_is_read(hide):
    m = android_manifest.parse_manifest(axml(RISKY_APP, hide_attr_names=hide))
    assert m is not None and m.tag == "manifest" and m.attrs["package"] == "com.acme.bank"
    app = next(m.iter("application"))
    assert app.flag("debuggable") is True and app.flag("allowBackup") is False
    assert [a.attrs["name"] for a in app.iter("activity")] == [".Main", ".Transfer"]


def test_findings_come_from_a_real_apk_manifest(tmp_path):
    apk = make_apk(tmp_path, axml(RISKY_APP))
    root = safe_extract_zip(apk, tmp_path / "source", unwrap=False)
    assert b"debuggable" not in (root / "AndroidManifest.xml").read_bytes()  # really binary: no ASCII text to grep
    results, art = mobile_security.scan_mobile(ctx_for(root))
    by_code = {r.code: r for r in results}
    assert {"MOBILE-DEBUGGABLE", "MOBILE-CLEARTEXT", "MOBILE-EXPORTED", "MOBILE-PERMS"} <= set(by_code)
    assert "MOBILE-BACKUP" not in by_code  # allowBackup="false"
    exported = by_code["MOBILE-EXPORTED"].description
    assert ".Transfer" in exported and ".Main" not in exported and ".Sync" not in exported and ".Private" not in exported
    assert by_code["MOBILE-PERMS"].status == "failed"  # 4 sensitive permissions
    assert art is not None and art["name"] == "mobile-security.log"


def test_one_protected_component_does_not_hide_an_open_one(tmp_path):
    src = tmp_path / "app" / "src" / "main"
    src.mkdir(parents=True)
    (src / "AndroidManifest.xml").write_text(
        f'<manifest xmlns:android="{ANDROID_NS}" package="com.acme"><application>'
        '<activity android:name=".Open" android:exported="true"/>'
        '<receiver android:name=".Guarded" android:exported="true" android:permission="x.SIGN"/>'
        "</application></manifest>"
    )
    results, _ = mobile_security.scan_mobile(ctx_for(tmp_path))
    exported = next(r for r in results if r.code == "MOBILE-EXPORTED")
    assert ".Open" in exported.description and ".Guarded" not in exported.description


def test_an_intent_filter_exports_by_default_before_android_12(tmp_path):
    def manifest(target):
        return (f'<manifest xmlns:android="{ANDROID_NS}"><uses-sdk android:targetSdkVersion="{target}"/><application>'
                '<receiver android:name=".Boot"><intent-filter><action android:name="android.intent.action.BOOT_COMPLETED"/></intent-filter></receiver>'
                "</application></manifest>")  # fmt: skip

    (tmp_path / "AndroidManifest.xml").write_text(manifest(30))
    assert any(r.code == "MOBILE-EXPORTED" for r in mobile_security.scan_mobile(ctx_for(tmp_path))[0])
    (tmp_path / "AndroidManifest.xml").write_text(manifest(34))
    assert not any(r.code == "MOBILE-EXPORTED" for r in mobile_security.scan_mobile(ctx_for(tmp_path))[0])


def test_an_app_bundle_manifest_is_reported_not_passed(tmp_path):
    (tmp_path / "BundleConfig.pb").write_bytes(b"\x0a\x02\x08\x01")
    (tmp_path / "base" / "manifest").mkdir(parents=True)
    (tmp_path / "base" / "manifest" / "AndroidManifest.xml").write_bytes(b"\x0a\x08manifest\x1a\x00")
    results, _ = mobile_security.scan_mobile(ctx_for(tmp_path))
    assert [r.status for r in results] == ["blocked"] and results[0].code == "MOBILE-UNREAD"


# ── iOS packages ─────────────────────────────────────────────────────────────
def make_ipa(tmp: Path, signed: bool) -> Path:
    ipa = tmp / "artifact.ipa"
    with zipfile.ZipFile(ipa, "w") as z:
        z.writestr("Payload/Demo.app/Info.plist", plistlib.dumps({"CFBundleIdentifier": "com.acme.demo", "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True}}, fmt=plistlib.FMT_BINARY))
        z.writestr("Payload/Demo.app/Demo", b"\xcf\xfa\xed\xfe")
        z.writestr("Payload/Demo.app/Frameworks/X.framework/Info.plist", plistlib.dumps({"NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True}}))
        if signed:
            z.writestr("Payload/Demo.app/_CodeSignature/CodeResources", b"<plist/>")
    return ipa


def test_an_ipa_is_recognised_as_an_ios_app(tmp_path):
    root = safe_extract_zip(make_ipa(tmp_path, signed=False), tmp_path / "source", unwrap=False)
    d = analyze(root)
    assert d["applicationType"] == "mobile-artifact" and "iOS" in d["frameworks"]
    results, _ = mobile_security.scan_mobile(ctx_for(root, d))
    ats = [r for r in results if r.code == "MOBILE-IOS-ATS"]
    assert len(ats) == 1 and "X.framework" not in ats[0].reproduction  # the app's plist, not a framework's
    assert mobile_ui_adapter.platform_blocker(root) and mobile.android_ui_blocker("ipa", d)


def test_unwrapping_would_hide_the_ipa(tmp_path):
    root = safe_extract_zip(make_ipa(tmp_path, signed=False), tmp_path / "source")
    assert root.name == "Payload"  # why intake keeps the layout for packages


@pytest.mark.parametrize("signed", [False, True])
def test_ipa_signing(tmp_path, signed):
    root = safe_extract_zip(make_ipa(tmp_path, signed), tmp_path / "source", unwrap=False)
    assert deployment_adapter.mobile_package_signing(root).status == ("passed" if signed else "failed")


# ── APK signing ──────────────────────────────────────────────────────────────
def test_a_v2_only_apk_counts_as_signed(tmp_path):
    # Modern APKs (minSdk 24+) carry only the v2/v3 signing block, nothing in META-INF.
    apk = make_apk(tmp_path, axml(RISKY_APP), {"res/raw/pad": b"APK Sig Block 42"})
    root = safe_extract_zip(apk, tmp_path / "source", unwrap=False)
    r = deployment_adapter.mobile_package_signing(root)
    assert r.status == "passed" and "v2/v3" in r.description


def test_an_unsigned_apk_fails(tmp_path):
    root = safe_extract_zip(make_apk(tmp_path, axml(RISKY_APP)), tmp_path / "source", unwrap=False)
    assert deployment_adapter.mobile_package_signing(root).status == "failed"


# ── Maestro ──────────────────────────────────────────────────────────────────
def test_the_ai_flow_uses_the_apps_real_id(tmp_path, monkeypatch):
    root = safe_extract_zip(make_apk(tmp_path, axml(RISKY_APP)), tmp_path / "source", unwrap=False)
    assert mobile_ui_adapter.android_package(root) == "com.acme.bank"
    monkeypatch.setattr(mobile_ui_adapter.ai_settings, "status", lambda: {"configured": True})
    calls = []

    def fake_chat(system, prompt, max_tokens=1024, timeout_s=60.0):
        calls.append(prompt)
        return "```yaml\nappId: com.example.app\n---\n- launchApp\n- assertVisible: 'Login'\n```", "model"

    monkeypatch.setattr(mobile_ui_adapter.ai_client, "chat", fake_chat)
    flow, why = mobile_ui_adapter.generate_flow(ctx_for(root), "com.acme.bank")
    assert why is None and calls and "com.acme.bank" in calls[0]
    assert flow.startswith("appId: com.acme.bank\n---") and "launchApp" in flow and "```" not in flow


def test_without_maestro_or_a_device_ui_is_blocked_not_passed(tmp_path, monkeypatch):
    root = safe_extract_zip(make_apk(tmp_path, axml(RISKY_APP)), tmp_path / "source", unwrap=False)
    (root / ".maestro").mkdir()
    (root / ".maestro" / "login.yaml").write_text("appId: com.acme.bank\n---\n- launchApp\n")
    monkeypatch.setattr(mobile_ui_adapter.shutil, "which", lambda _name: None)
    out = mobile_ui_adapter.run_mobile_ui(ctx_for(root))
    assert out.status == "blocked" and "Maestro" in out.detail
    assert [r.status for r in out.results] == ["blocked"]


# ── What can run ─────────────────────────────────────────────────────────────
def test_which_mobile_checks_need_a_target():
    d = {"applicationType": "mobile-app", "frameworks": ["Flutter"]}
    assert not mobile.needs_target(d, "ui") and not mobile.needs_target(d, "deployment") and not mobile.needs_target(d, "security")
    assert mobile.needs_target(d, "api") and mobile.needs_target(d, "performance")
    assert mobile.needs_target({"applicationType": "web-frontend"}, "ui")
    assert mobile.android_ui_blocker(None, d) is None
    assert mobile.android_ui_blocker("aab", d) and mobile.android_ui_blocker(None, {"frameworks": ["iOS"]})
