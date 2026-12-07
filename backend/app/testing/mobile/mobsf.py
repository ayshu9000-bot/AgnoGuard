"""Optional MobSF (Mobile Security Framework) REST API adapter for deep APK static analysis.

When `AGNOGUARD_MOBSF_URL` and `AGNOGUARD_MOBSF_API_KEY` are configured, uploads an APK
artifact, triggers a static scan, and translates high/medium findings into AgnoGuard
`ResultData` items tagged with OWASP MASVS references and `validation_status="potential"`.
When unconfigured, reports `status="skipped"` so the assessment transparently records the gap.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from ...config import settings
from ..redact import redact
from ..base import ResultData, RunContext

_SEVERITY_MAP = {
    "high": "high",
    "critical": "critical",
    "warning": "medium",
    "medium": "medium",
    "info": "low",
    "low": "low",
}


def _find_apk(ctx: RunContext) -> Path | None:
    if ctx.product_root is None:
        return None
    for candidate in (ctx.product_root.parent / "artifact.apk", ctx.product_root / "artifact.apk"):
        if candidate.is_file():
            return candidate
    apks = list(ctx.product_root.rglob("*.apk"))
    return apks[0] if apks else None


def _parse_mobsf_report(report: dict[str, Any], apk_name: str, max_findings: int = 30) -> list[ResultData]:
    results: list[ResultData] = []

    manifest_items = report.get("manifest_analysis")
    if isinstance(manifest_items, dict):
        manifest_items = manifest_items.get("manifest_findings") or []
    if isinstance(manifest_items, list):
        for item in manifest_items:
            if not isinstance(item, dict):
                continue
            sev = _SEVERITY_MAP.get(str(item.get("severity") or "").lower(), "medium")
            if sev == "low":
                continue
            title = str(item.get("title") or item.get("name") or "MobSF manifest finding")[:180]
            desc = redact(str(item.get("description") or item.get("desc") or title))[:400]
            results.append(
                ResultData(
                    name=title,
                    status="failed",
                    severity=sev,
                    code="MOBSF-MANIFEST",
                    description=desc,
                    reproduction=apk_name,
                    standard_ref="MASVS-PLATFORM-1",
                    validation_status="potential",
                )
            )

    code_items = report.get("code_analysis")
    if isinstance(code_items, dict):
        findings_dict = code_items.get("findings") if isinstance(code_items.get("findings"), dict) else code_items
        for rule_id, entry in list(findings_dict.items()):
            if not isinstance(entry, dict):
                continue
            meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else entry
            sev = _SEVERITY_MAP.get(str(meta.get("severity") or "").lower(), "medium")
            if sev == "low":
                continue
            desc = redact(str(meta.get("description") or rule_id))[:400]
            masvs = str(meta.get("masvs") or "MASVS-CODE-4")[:40]
            results.append(
                ResultData(
                    name=f"MobSF: {str(rule_id)[:160]}",
                    status="failed",
                    severity=sev,
                    code=f"MOBSF-{str(rule_id)[:40].upper()}",
                    description=desc,
                    reproduction=apk_name,
                    standard_ref=masvs,
                    validation_status="potential",
                )
            )

    if len(results) > max_findings:
        results = results[:max_findings]
    return results


def scan_apk_with_mobsf(
    ctx: RunContext,
    client: httpx.Client | None = None,
) -> tuple[list[ResultData], list[str]]:
    """Run MobSF static analysis on the product APK if configured."""
    apk = _find_apk(ctx)
    if apk is None:
        return [], []

    base_url = (settings.mobsf_url or "").strip().rstrip("/")
    api_key = settings.mobsf_api_key.get_secret_value().strip() if settings.mobsf_api_key else ""
    if not base_url or not api_key:
        return [
            ResultData(
                name="MobSF APK static analysis",
                status="skipped",
                code="MOBSF-UNCONFIGURED",
                description="MobSF is not configured (set AGNOGUARD_MOBSF_URL and AGNOGUARD_MOBSF_API_KEY to enable deep APK decompilation).",
                validation_status="not_tested",
            )
        ], ["  [INFO] MobSF skipped (AGNOGUARD_MOBSF_URL / AGNOGUARD_MOBSF_API_KEY not set)."]

    headers = {"Authorization": api_key}
    timeout = float(settings.mobsf_timeout_s)
    log: list[str] = [f"  [MobSF] Uploading {apk.name} to {base_url}"]
    own_client = client is None
    http = client or httpx.Client(timeout=timeout)
    try:
        with apk.open("rb") as fh:
            up = http.post(f"{base_url}/api/v1/upload", headers=headers, files={"file": (apk.name, fh, "application/vnd.android.package-archive")})
        if up.status_code != 200:
            msg = redact(up.text[:200])
            log.append(f"  [ERROR] MobSF upload failed ({up.status_code}): {msg}")
            return [ResultData(name="MobSF APK static analysis", status="error", code="MOBSF-UPLOAD", error=f"HTTP {up.status_code}: {msg}", validation_status="inconclusive")], log

        upload_data = up.json()
        scan_hash = upload_data.get("hash")
        if not scan_hash:
            return [ResultData(name="MobSF APK static analysis", status="error", code="MOBSF-UPLOAD", error="MobSF upload did not return a scan hash.", validation_status="inconclusive")], log

        sc = http.post(f"{base_url}/api/v1/scan", headers=headers, data={"hash": scan_hash, "scan_type": upload_data.get("scan_type", "apk"), "file_name": upload_data.get("file_name", apk.name)})
        if sc.status_code != 200:
            msg = redact(sc.text[:200])
            log.append(f"  [ERROR] MobSF scan failed ({sc.status_code}): {msg}")
            return [ResultData(name="MobSF APK static analysis", status="error", code="MOBSF-SCAN", error=f"HTTP {sc.status_code}: {msg}", validation_status="inconclusive")], log

        rep = http.post(f"{base_url}/api/v1/report_json", headers=headers, data={"hash": scan_hash})
        if rep.status_code != 200:
            msg = redact(rep.text[:200])
            log.append(f"  [ERROR] MobSF report fetch failed ({rep.status_code}): {msg}")
            return [ResultData(name="MobSF APK static analysis", status="error", code="MOBSF-REPORT", error=f"HTTP {rep.status_code}: {msg}", validation_status="inconclusive")], log

        findings = _parse_mobsf_report(rep.json(), apk.name)
        if not findings:
            findings = [
                ResultData(
                    name="MobSF APK static analysis",
                    status="passed",
                    code="MOBSF-CLEAN",
                    description=f"MobSF scanned {apk.name} and reported no medium/high/critical findings.",
                    reproduction=apk.name,
                    standard_ref="MASVS-CODE-4",
                    validation_status="verified",
                )
            ]
        log.append(f"  [MobSF] Completed {apk.name}: {len(findings)} result(s)")
        return findings, log
    except (httpx.HTTPError, OSError, ValueError) as exc:
        err = redact(str(exc))[:240]
        log.append(f"  [ERROR] MobSF exception: {err}")
        return [ResultData(name="MobSF APK static analysis", status="error", code="MOBSF-ERR", error=err, validation_status="inconclusive")], log
    finally:
        if own_client:
            http.close()
