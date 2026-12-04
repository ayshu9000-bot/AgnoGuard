"""Mobile manifest security checks: AndroidManifest.xml and the iOS Info.plist.

Reads plain XML manifests from source repositories and compiled (binary) manifests from APKs
through `android_manifest`, and checks each component separately. Read-only. Writes a
`mobile-security.log` artifact for the Separate Tool Logs view.

What it does not do, and says so in the log instead of passing silently:
- App bundle (.aab) manifests are protobuf and are not read.
- Compiled code (.dex, Mach-O) is not decompiled. Secrets in text files are found by Gitleaks.
"""

from __future__ import annotations

import plistlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from .. import evidence
from . import mobsf_adapter
from .android_manifest import Element, ManifestError, read_manifest
from .base import ResultData, RunContext

# Runtime ("dangerous") permissions that reach personal data or sensors.
DANGEROUS_PERMISSIONS = frozenset({
    "READ_SMS", "RECEIVE_SMS", "SEND_SMS", "READ_CONTACTS", "WRITE_CONTACTS", "READ_CALL_LOG", "WRITE_CALL_LOG",
    "READ_PHONE_STATE", "CALL_PHONE", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION", "ACCESS_BACKGROUND_LOCATION",
    "RECORD_AUDIO", "CAMERA", "READ_CALENDAR", "WRITE_CALENDAR", "BODY_SENSORS", "READ_EXTERNAL_STORAGE",
    "WRITE_EXTERNAL_STORAGE", "READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO", "READ_MEDIA_AUDIO",
})  # fmt: skip
COMPONENTS = ("activity", "activity-alias", "service", "receiver", "provider")
MAX_MANIFESTS = 30

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "build", "dist", ".gradle", "Pods", "intermediates", "generated"}


def _find(root: Path, name: str) -> list[Path]:
    found: list[Path] = []
    for p in root.rglob(name):
        rel_parts = p.relative_to(root).parts
        if any(part in _SKIP_DIRS for part in rel_parts) or not p.is_file():
            continue
        # Info.plist of bundled frameworks and plugins describes them, not the app.
        if name == "Info.plist" and any(part.endswith((".framework", ".appex", ".bundle")) for part in rel_parts[:-1]):
            continue
        # Test and debug source sets are not shipped in a release build.
        if name == "AndroidManifest.xml" and any(part in ("test", "androidTest", "debug") for part in rel_parts[:-1]):
            continue
        found.append(p)
        if len(found) >= MAX_MANIFESTS:
            break
    return found


def _launcher(component: Element) -> bool:
    """The app's launcher activity has to be exported; it isn't a finding."""
    for f in component.iter("intent-filter"):
        actions = {a.attrs.get("name", "") for a in f.iter("action")}
        categories = {c.attrs.get("name", "") for c in f.iter("category")}
        if "android.intent.action.MAIN" in actions and "android.intent.category.LAUNCHER" in categories:
            return True
    return False


def _exported(component: Element, target_sdk: int | None) -> bool:
    explicit = component.flag("exported")
    if explicit is not None:
        return explicit
    # Before Android 12 (API 31) a component with an intent filter was exported by default.
    has_filter = any(True for _ in component.iter("intent-filter"))
    return has_filter and (target_sdk is None or target_sdk < 31)


def _int(v: str | None) -> int | None:
    try:
        return int(v, 0) if v is not None else None
    except ValueError:
        return None


def check_android(manifest: Element, rel: str) -> tuple[list[ResultData], list[str]]:
    """Findings for one parsed AndroidManifest.xml, plus log lines."""
    results: list[ResultData] = []
    log: list[str] = []
    app = next(manifest.iter("application"), None)
    uses_sdk = next(manifest.iter("uses-sdk"), None)
    target_sdk = _int(uses_sdk.attrs.get("targetSdkVersion")) if uses_sdk else None
    log.append(f"  package={manifest.attrs.get('package', '?')} targetSdk={target_sdk if target_sdk is not None else 'not in manifest'}")

    def add(name: str, severity: str, code: str, description: str, standard_ref: str | None = None) -> None:
        results.append(
            ResultData(
                name=name,
                status="failed",
                severity=severity,
                code=code,
                description=description,
                reproduction=rel,
                standard_ref=standard_ref,
                validation_status="verified",
            )
        )
        log.append(f"  [{severity.upper()}] {code}: {description}")

    if app is not None:
        if app.flag("debuggable"):
            add("Android debuggable build", "high", "MOBILE-DEBUGGABLE",
                f'android:debuggable="true" in {rel}. Anyone with the device can attach a debugger and read app data. Release builds must not be debuggable.',
                "MASVS-RESILIENCE-4")
        if app.flag("usesCleartextTraffic"):
            add("Cleartext HTTP allowed", "high", "MOBILE-CLEARTEXT",
                f'android:usesCleartextTraffic="true" in {rel}. Traffic over plain HTTP can be read and changed on the network.',
                "MASVS-NETWORK-1")
        if app.flag("allowBackup"):
            add("App data backup allowed", "medium", "MOBILE-BACKUP",
                f'android:allowBackup="true" in {rel}. App data can be copied off the device with adb backup.',
                "MASVS-STORAGE-1")

        open_components = []
        unverified_deeplinks = []
        for kind in COMPONENTS:
            for c in app.iter(kind):
                if _exported(c, target_sdk) and not c.attrs.get("permission") and not _launcher(c):
                    open_components.append(f"{kind} {c.attrs.get('name', '?')}")
                if kind in ("activity", "activity-alias"):
                    for flt in c.iter("intent-filter"):
                        auto_verify = (flt.attrs.get("autoVerify") or "").lower() == "true"
                        schemes = [d.attrs.get("scheme") for d in flt.iter("data") if d.attrs.get("scheme")]
                        if schemes and not auto_verify:
                            unverified_deeplinks.append(f"{c.attrs.get('name', '?')} ({','.join(schemes[:3])})")
        if open_components:
            shown = ", ".join(open_components[:8]) + (f" and {len(open_components) - 8} more" if len(open_components) > 8 else "")
            add("Exported components without a permission", "medium", "MOBILE-EXPORTED",
                f"Other apps can start these components in {rel}: {shown}. Add android:permission or set android:exported=\"false\".",
                "MASVS-PLATFORM-1")
        if unverified_deeplinks:
            shown_dl = ", ".join(unverified_deeplinks[:5])
            add("Unverified deep links / custom URL schemes", "medium", "MOBILE-DEEPLINK",
                f"Exported activities handle deep links without android:autoVerify=\"true\" in {rel}: {shown_dl}. Validate incoming intent URIs.",
                "MASVS-PLATFORM-3")

    requested = sorted({p.attrs.get("name", "").rsplit(".", 1)[-1] for p in manifest.iter("uses-permission")} & DANGEROUS_PERMISSIONS)
    if requested:
        many = len(requested) > 3
        results.append(ResultData(
            name="Sensitive Android permissions", status="failed" if many else "passed", severity="medium" if many else "low",
            code="MOBILE-PERMS", reproduction=rel, standard_ref="MASVS-PRIVACY-1", validation_status="verified",
            description=f"Requests {len(requested)} sensitive permission(s) in {rel}: {', '.join(requested)}. Check each one is needed.",
        ))  # fmt: skip
        log.append(f"  [INFO] sensitive permissions: {', '.join(requested)}")
    return results, log


def check_network_security_config(root: Path) -> tuple[list[ResultData], list[str]]:
    """Inspect Android network_security_config.xml for cleartext traffic or user-CA trust."""
    results: list[ResultData] = []
    log: list[str] = []
    for nsc in _find(root, "network_security_config.xml"):
        rel = nsc.relative_to(root).as_posix()
        try:
            tree = ET.fromstring(nsc.read_bytes())
        except ET.ParseError:
            continue
        cleartext = any((el.attrib.get("cleartextTrafficPermitted") or "").lower() == "true" for el in tree.iter())
        if cleartext:
            results.append(ResultData(
                name="Network Security Config allows cleartext traffic",
                status="failed",
                severity="high",
                code="MOBILE-NSC-CLEARTEXT",
                description=f"cleartextTrafficPermitted=\"true\" found in {rel}.",
                reproduction=rel,
                standard_ref="MASVS-NETWORK-1",
                validation_status="verified",
            ))
            log.append(f"  [HIGH] MOBILE-NSC-CLEARTEXT: cleartextTrafficPermitted=true in {rel}")
        user_ca = any((el.attrib.get("src") or "").lower() == "user" for el in tree.iter("certificates"))
        if user_ca:
            results.append(ResultData(
                name="Network Security Config trusts user-installed CAs",
                status="failed",
                severity="medium",
                code="MOBILE-NSC-USERCA",
                description=f"<certificates src=\"user\"/> found in {rel}; release builds should not trust user-added CAs.",
                reproduction=rel,
                standard_ref="MASVS-NETWORK-2",
                validation_status="verified",
            ))
            log.append(f"  [MEDIUM] MOBILE-NSC-USERCA: trusts user CAs in {rel}")
    return results, log


_WEBVIEW_JS_RE = re.compile(r"addJavascriptInterface\s*\(")
_TLS_TRUST_ALL_RE = re.compile(r"(TrustAllCerts|ALLOW_ALL_HOSTNAME_VERIFIER|setHostnameVerifier\s*\(\s*SSLSocketFactory\.ALLOW_ALL)")


def check_mobile_source_patterns(root: Path) -> tuple[list[ResultData], list[str]]:
    """Lightweight static checks on Kotlin/Java mobile source for WebView JS bridges and TLS bypasses."""
    results: list[ResultData] = []
    log: list[str] = []
    checked_files = 0
    for ext in ("*.kt", "*.java"):
        for src in root.rglob(ext):
            rel_parts = src.relative_to(root).parts
            if any(part in _SKIP_DIRS for part in rel_parts) or not src.is_file():
                continue
            checked_files += 1
            if checked_files > 400:
                break
            try:
                text = src.read_text(encoding="utf-8", errors="ignore")[:200_000]
            except OSError:
                continue
            rel = src.relative_to(root).as_posix()
            if _WEBVIEW_JS_RE.search(text) and "setJavaScriptEnabled" in text:
                results.append(ResultData(
                    name="WebView JavaScript interface exposed",
                    status="failed",
                    severity="medium",
                    code="MOBILE-WEBVIEW-JS",
                    description=f"{rel} enables JavaScript and exposes addJavascriptInterface(). Verify untrusted URLs cannot be loaded.",
                    reproduction=rel,
                    standard_ref="MASVS-PLATFORM-2",
                    validation_status="potential",
                ))
                log.append(f"  [MEDIUM] MOBILE-WEBVIEW-JS: {rel}")
            if _TLS_TRUST_ALL_RE.search(text):
                results.append(ResultData(
                    name="Insecure TLS hostname/certificate bypass pattern",
                    status="failed",
                    severity="high",
                    code="MOBILE-TLS-BYPASS",
                    description=f"{rel} contains a permissive TLS trust/hostname verifier pattern.",
                    reproduction=rel,
                    standard_ref="MASVS-NETWORK-1",
                    validation_status="potential",
                ))
                log.append(f"  [HIGH] MOBILE-TLS-BYPASS: {rel}")
    return results, log


def check_ios(data: dict[str, Any], rel: str) -> tuple[list[ResultData], list[str]]:
    results: list[ResultData] = []
    log: list[str] = [f"  bundle={data.get('CFBundleIdentifier', '?')}"]
    ats = data.get("NSAppTransportSecurity")
    if isinstance(ats, dict) and ats.get("NSAllowsArbitraryLoads") is True:
        results.append(ResultData(
            name="iOS App Transport Security disabled", status="failed", severity="high", code="MOBILE-IOS-ATS", reproduction=rel,
            standard_ref="MASVS-NETWORK-1", validation_status="verified",
            description=f"NSAllowsArbitraryLoads is true in {rel}, so the app may connect over plain HTTP.",
        ))  # fmt: skip
        log.append("  [HIGH] MOBILE-IOS-ATS: NSAllowsArbitraryLoads=true")
    return results, log


def scan_mobile(ctx: RunContext) -> tuple[list[ResultData], dict[str, Any] | None]:
    """Check Android manifests and iOS Info.plist files; return findings and the log artifact."""
    if ctx.product_root is None or not ctx.product_root.is_dir():
        return [], None
    root = ctx.product_root
    results: list[ResultData] = []
    log: list[str] = [f"[mobile-security] Scanning {root.name}"]
    checked = 0
    not_checked: list[str] = []

    for mf in _find(root, "AndroidManifest.xml"):
        rel = mf.relative_to(root).as_posix()
        try:
            manifest = read_manifest(mf)
        except (ManifestError, OSError) as exc:
            not_checked.append(f"{rel} ({exc})")
            log.append(f"Android manifest {rel}: could not be read ({exc})")
            continue
        if manifest is None:
            not_checked.append(f"{rel} (app-bundle protobuf manifest)")
            log.append(f"Android manifest {rel}: app-bundle (protobuf) format, not checked. Upload the .apk to check it.")
            continue
        checked += 1
        log.append(f"Android manifest {rel}:")
        found, lines = check_android(manifest, rel)
        results += found
        log += lines

    for pl in _find(root, "Info.plist"):
        rel = pl.relative_to(root).as_posix()
        try:
            data = plistlib.loads(pl.read_bytes())  # XML and binary plists
        except Exception as exc:  # noqa: BLE001 - any unreadable plist is reported, not fatal
            not_checked.append(f"{rel} ({type(exc).__name__})")
            log.append(f"Info.plist {rel}: could not be read")
            continue
        if not isinstance(data, dict):
            continue
        checked += 1
        log.append(f"Info.plist {rel}:")
        found, lines = check_ios(data, rel)
        results += found
        log += lines

    nsc_results, nsc_lines = check_network_security_config(root)
    results += nsc_results
    log += nsc_lines

    src_results, src_lines = check_mobile_source_patterns(root)
    results += src_results
    log += src_lines

    mobsf_results, mobsf_lines = mobsf_adapter.scan_apk_with_mobsf(ctx)
    results += mobsf_results
    log += mobsf_lines

    if not_checked:
        results.append(ResultData(
            name="Mobile manifests not checked", status="blocked", code="MOBILE-UNREAD",
            description="These manifests could not be checked: " + "; ".join(not_checked[:5]),
        ))  # fmt: skip
    if checked == 0 and not not_checked:
        log.append("No AndroidManifest.xml or Info.plist found.")
        results.append(ResultData(name="Mobile manifest check", status="blocked", code="MOBILE-NONE",
                                  description="No AndroidManifest.xml or Info.plist was found, so nothing was checked."))  # fmt: skip
    elif checked and not any(r.status == "failed" for r in results):
        results.append(ResultData(name="Mobile manifest check", status="passed",
                                  description=f"Checked {checked} manifest(s); no insecure settings found."))  # fmt: skip

    log.append(f"[mobile-security] Done: {checked} manifest(s) checked, {len(results)} result(s).")
    art = evidence.store_text(ctx.run_id, "mobile-security.log", "\n".join(log), "log", "Mobile Manifest Security", secrets=ctx.secrets)
    return results, art
