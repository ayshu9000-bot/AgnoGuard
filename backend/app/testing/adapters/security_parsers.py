"""Turns each scanner's JSON report into one common Finding. Pure functions: no Docker, no network."""

import json
from dataclasses import dataclass
from typing import Any

SEVERITIES = ("critical", "high", "medium", "low", "info")
_RANK = {s: i for i, s in enumerate(SEVERITIES)}


@dataclass
class Finding:
    tool: str  # semgrep | gitleaks | osv-scanner | trivy | zap
    kind: str  # code | secret | dependency | config | web
    severity: str
    rule: str
    title: str
    location: str = ""
    detail: str = ""
    fix: str = ""
    key: str = ""  # same key = same issue found by two tools


def rank(f: Finding) -> tuple[int, str, str]:
    return (_RANK.get(f.severity, 9), f.rule, f.location)


def _load(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def clean_path(path: str) -> str:
    """Paths as the owner knows them: no container prefix."""
    path = (path or "").replace("\\", "/")
    for prefix in ("/src/", "src/"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path.lstrip("/")


def cvss_to_severity(score: float) -> str:
    return "critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4 else "low"


# ── Semgrep (code) ───────────────────────────────────────────────────────────
_SEMGREP = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


def parse_semgrep(text: str) -> list[Finding] | None:
    data = _load(text)
    if not isinstance(data, dict) or "results" not in data:
        return None
    out = []
    for r in data["results"]:
        extra = r.get("extra") or {}
        meta = extra.get("metadata") or {}
        sev = _SEMGREP.get(str(extra.get("severity")).upper(), "low")
        if str(meta.get("impact", "")).upper() == "HIGH" and sev == "medium":
            sev = "high"
        rule = str(r.get("check_id") or "semgrep").rsplit(".", 1)[-1]
        line = (r.get("start") or {}).get("line")
        loc = clean_path(str(r.get("path") or "")) + (f":{line}" if line else "")
        cwe = meta.get("cwe")
        cwe = ", ".join(cwe) if isinstance(cwe, list) else (cwe or "")
        out.append(Finding("semgrep", "code", sev, rule, str(extra.get("message") or rule).strip()[:400], loc, f"{cwe}".strip(), str(extra.get("fix") or "")[:300]))
    return out


# ── Gitleaks (secrets) ───────────────────────────────────────────────────────
def parse_gitleaks(text: str) -> list[Finding] | None:
    data = _load(text) if text.strip() else []
    if not isinstance(data, list):
        return None
    out: list[Finding] = []
    per_file_rule: dict[tuple[str, str], int] = {}
    for r in data:
        if not isinstance(r, dict):
            continue
        rule = str(r.get("RuleID") or "secret")
        file_path = clean_path(str(r.get("File") or ""))
        line = r.get("StartLine")
        col = r.get("StartColumn")
        loc = f"{file_path}:{line}" + (f":{col}" if col is not None else "")
        bucket = (file_path, rule)
        count = per_file_rule.get(bucket, 0) + 1
        per_file_rule[bucket] = count
        if count > 5:
            continue
        desc = str(r.get("Description") or "Possible secret").strip()[:200]
        match_preview = str(r.get("Match") or "").strip()[:80]
        detail = f"Match: {match_preview}" if match_preview else ""
        out.append(
            Finding(
                "gitleaks",
                "secret",
                "high",
                rule,
                desc,
                loc,
                detail,
                "Remove it from the code, rotate the secret, and load it from an environment variable.",
                key=f"secret:{rule}:{loc}",
            )
        )
    return out


# ── OSV-Scanner (dependencies) ───────────────────────────────────────────────
def _osv_severity(vuln: dict[str, Any], group_max: Any) -> str:
    named = str((vuln.get("database_specific") or {}).get("severity", "")).lower()
    named = {"moderate": "medium"}.get(named, named)
    if named in SEVERITIES:
        return named
    try:
        return cvss_to_severity(float(group_max))
    except (TypeError, ValueError):
        return "medium"


def parse_osv(text: str) -> list[Finding] | None:
    data = _load(text) if text.strip() else {"results": []}
    if not isinstance(data, dict):
        return None
    out = []
    for res in data.get("results") or []:
        source = clean_path(str((res.get("source") or {}).get("path") or ""))
        for pkg in res.get("packages") or []:
            info = pkg.get("package") or {}
            name, version = str(info.get("name") or "?"), str(info.get("version") or "?")
            group_max = {i: g.get("max_severity") for g in pkg.get("groups") or [] for i in g.get("ids") or []}
            seen: set[str] = set()
            for v in pkg.get("vulnerabilities") or []:
                vid = str(v.get("id") or "")
                aliases = [str(a) for a in v.get("aliases") or []]
                cve = next((a for a in aliases if a.startswith("CVE-")), vid)
                if cve in seen:
                    continue
                seen.add(cve)
                fixed = sorted({e["fixed"] for a in v.get("affected") or [] for rg in a.get("ranges") or [] for e in rg.get("events") or [] if e.get("fixed")})
                out.append(Finding(
                    "osv-scanner", "dependency", _osv_severity(v, group_max.get(vid)), cve, f"{name} {version}: {str(v.get('summary') or vid)[:200]}",
                    f"{source}", "", f"Upgrade {name} to {fixed[0]} or later." if fixed else "", key=f"dep:{name}:{cve}",
                ))  # fmt: skip
    return out


# ── Trivy (dependencies and configuration) ───────────────────────────────────
def parse_trivy(text: str) -> list[Finding] | None:
    data = _load(text)
    if not isinstance(data, dict):
        return None
    out = []
    for res in data.get("Results") or []:
        target = clean_path(str(res.get("Target") or ""))
        for v in res.get("Vulnerabilities") or []:
            sev = str(v.get("Severity", "")).lower()
            name = str(v.get("PkgName") or "?")
            vid = str(v.get("VulnerabilityID") or "")
            fixed = str(v.get("FixedVersion") or "")
            out.append(Finding(
                "trivy", "dependency", sev if sev in SEVERITIES else "medium", vid, f"{name} {v.get('InstalledVersion', '?')}: {str(v.get('Title') or vid)[:200]}",
                target, "", f"Upgrade {name} to {fixed.split(',')[0].strip()} or later." if fixed else "", key=f"dep:{name}:{vid}",
            ))  # fmt: skip
        for m in res.get("Misconfigurations") or []:
            sev = str(m.get("Severity", "")).lower()
            line = (m.get("CauseMetadata") or {}).get("StartLine")
            out.append(Finding(
                "trivy", "config", sev if sev in SEVERITIES else "medium", str(m.get("ID") or "misconfig"), str(m.get("Title") or m.get("Message") or "Misconfiguration")[:200],
                target + (f":{line}" if line else ""), str(m.get("Message") or "")[:300], str(m.get("Resolution") or "")[:300],
            ))  # fmt: skip
    return out


# ── ZAP baseline (running app, passive) ──────────────────────────────────────
_ZAP = {"3": "high", "2": "medium", "1": "low", "0": "info"}


def parse_zap(text: str, base_url: str = "", public_url: str = "") -> list[Finding] | None:
    data = _load(text)
    if not isinstance(data, dict) or "site" not in data:
        return None
    out = []
    for site in data.get("site") or []:
        for a in site.get("alerts") or []:
            inst = a.get("instances") or []
            first = str((inst[0].get("uri") if inst else "") or "")
            if base_url and public_url:
                first = first.replace(base_url.rstrip("/"), public_url.rstrip("/"))
            solution = " ".join(str(a.get("solution") or "").replace("<p>", "").replace("</p>", " ").split())
            desc = " ".join(str(a.get("desc") or "").replace("<p>", "").replace("</p>", " ").split())
            out.append(Finding(
                "zap", "web", _ZAP.get(str(a.get("riskcode")), "info"), str(a.get("pluginid") or a.get("alertRef") or "zap"), str(a.get("name") or a.get("alert") or "Alert")[:200],
                first + (f" (+{len(inst) - 1} more)" if len(inst) > 1 else ""), desc[:400], solution[:300], key=f"zap:{a.get('pluginid')}",
            ))  # fmt: skip
    return out


# ── Hadolint (Dockerfile lint, deployment readiness) ─────────────────────────
_HADOLINT = {"error": "medium", "warning": "low", "info": "info", "style": "info"}


def parse_hadolint(text: str) -> list[Finding] | None:
    """Hadolint prints a JSON array on stdout (the container's output). Anything else is an error."""
    start, end = text.find("["), text.rfind("]")
    data = _load(text[start : end + 1]) if 0 <= start < end else ([] if not text.strip() else None)
    if not isinstance(data, list):
        return None
    out = []
    for r in data:
        code = str(r.get("code") or "DL")
        loc = f"{clean_path(str(r.get('file') or ''))}:{r.get('line')}"
        out.append(Finding("hadolint", "config", _HADOLINT.get(str(r.get("level")), "low"), code, str(r.get("message") or code)[:300], loc, "", f"See https://github.com/hadolint/hadolint/wiki/{code}" if code.startswith(("DL", "SC")) else ""))
    return out


# ── Scrubbing: reports are stored as evidence, so they must not carry the owner's code or secrets ──
def _scrub(text: str, edit: Any) -> str:
    data = _load(text)
    if data is None:
        return text
    edit(data)
    return json.dumps(data, indent=1)


def scrub_semgrep(text: str) -> str:
    """Semgrep copies the matching source lines (and matched values) into its report. A secret that sits
    on a flagged line would end up in the evidence, so only the finding itself is kept."""
    def edit(d: Any) -> None:
        for r in (d.get("results") or []) if isinstance(d, dict) else []:
            extra = r.get("extra") or {}
            for k in ("lines", "metavars", "fingerprint", "fix", "fix_regex"):
                extra.pop(k, None)
    return _scrub(text, edit)


def scrub_trivy(text: str) -> str:
    """Trivy's configuration findings include the source lines around the problem."""
    def edit(d: Any) -> None:
        for res in (d.get("Results") or []) if isinstance(d, dict) else []:
            for m in res.get("Misconfigurations") or []:
                (m.get("CauseMetadata") or {}).pop("Code", None)
    return _scrub(text, edit)


def scrub_zap(text: str) -> str:
    """ZAP's `evidence` is the matched part of a response (a Set-Cookie header, a token): dropped."""
    def edit(d: Any) -> None:
        for site in (d.get("site") or []) if isinstance(d, dict) else []:
            for a in site.get("alerts") or []:
                a.pop("otherinfo", None)
                for i in a.get("instances") or []:
                    for k in ("evidence", "otherinfo", "attack", "param"):
                        i.pop(k, None)
    return _scrub(text, edit)


def dedupe(findings: list[Finding]) -> list[Finding]:
    """The same issue reported by two tools is listed once (the first tool wins)."""
    seen: set[str] = set()
    out = []
    for f in findings:
        if f.key and f.key in seen:
            continue
        if f.key:
            seen.add(f.key)
        out.append(f)
    return out
