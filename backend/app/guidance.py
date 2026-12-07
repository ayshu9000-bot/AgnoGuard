"""Plain-language answers: what happened, why, and the one thing to do.

Every check that did not pass cleanly gets three sentences and (when there is one) an action. All wording is
in guidance_messages.json, per language (AGNOGUARD_LANGUAGE), so changing a sentence or adding a language is
a data change. Rules there pick the sentence from the check's state and the text the tools already produce.
This module never decides pass or fail: the report's verdict (fixed policy rules) stays the only verdict.
"""

import json
import re
from pathlib import Path
from typing import Any

from .config import settings
from .models import Product, TestRun
from .products import mobile

_ALL: dict[str, Any] = json.loads(Path(__file__).with_name("guidance_messages.json").read_text(encoding="utf-8"))
_RULES_CACHE: dict[str, list[tuple[dict[str, Any], re.Pattern[str] | None]]] = {}


def catalog() -> dict[str, Any]:
    """The messages in the chosen language, falling back to English."""
    return _ALL.get(settings.language) or _ALL["en"]


def languages() -> list[str]:
    return sorted(_ALL)


def _rules() -> list[tuple[dict[str, Any], re.Pattern[str] | None]]:
    lang = settings.language if settings.language in _ALL else "en"
    if lang not in _RULES_CACHE:
        _RULES_CACHE[lang] = [(r, re.compile(r["pattern"], re.I) if r.get("pattern") else None) for r in _ALL[lang]["rules"]]
    return _RULES_CACHE[lang]


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return ""


def label_of(key: str) -> str:
    return catalog()["labels"].get(key, key)


def _action(kind: str) -> dict[str, str] | None:
    text = catalog()["actions"].get(kind, "")
    return {"kind": kind, "label": text} if kind and kind != "none" and text else None


def explain(key: str, status: str, reason: str | None, run: TestRun | None = None, partial: list[dict[str, str]] | None = None) -> dict[str, Any] | None:
    """What happened, why, and what to do, for one check. None when it needs no explanation (done or running).
    `partial`: a finished check whose run left parts undecided (e.g. the pages behind a sign-in): [{name, description}]."""
    if status == "running" or (status == "done" and not partial):
        return None
    if partial:  # the coverage record already says everything the other undecided parts say
        partial = [x for x in partial if x["name"] == "Coverage"] or partial
    need = ((run.pause or {}).get("need") if run is not None and run.status == "needs-input" else None) or {}
    text = " | ".join(t for t in (reason, run.status_detail if run else None, run.error if run else None) if t)[:1500]
    if partial:
        text = " | ".join(f"{p['name']}: {p['description']}" for p in partial)[:1500]
    code = next(
        (
            rule["code"]
            for rule, pattern in _rules()
            if bool(rule.get("partial")) == bool(partial)
            and (not rule.get("status") or status in rule["status"])
            and (not rule.get("checks") or key in rule["checks"])
            and (not rule.get("pause") or need.get("kind") == rule["pause"])
            and (pattern is None or pattern.search(text))
        ),
        None,
    )
    cat = catalog()
    if code is None:  # nothing matched: say what the tools said, in the same three-part shape
        return {"code": "skipped" if status == "skipped" else "other", "tone": "info", "what": reason or text or label_of(key), "why": "", "fix": "", "action": None, "result": "na" if status == "skipped" else "blocked"}
    entry = cat["codes"][code]
    parts = " ".join(p["description"] or f"{p['name']}." for p in (partial or []))[:700]
    values = _Safe(path=need.get("path") or "/", check=label_of(key), reason=need.get("reason") or "", detail=text.split(" | ")[0].partition("test yet. ")[2], parts=parts)
    return {
        "code": code,
        "tone": entry["tone"],
        "what": entry["what"].format_map(values),
        "why": entry["why"].format_map(values),
        "fix": entry["fix"].format_map(values),
        "action": _action(entry.get("action", "none")),
        "result": entry["result"],
    }


def answer(checks: list[dict[str, Any]], verdict: str | None, product_ready: bool) -> dict[str, Any]:
    """One answer for the whole assessment. The verdict is the report's; nothing here can make a pass."""
    cat = catalog()
    counted = [c for c in checks if (c.get("guidance") or {}).get("result") != "na" and c["status"] != "skipped"]
    partly = [c for c in counted if (c.get("guidance") or {}).get("result") == "partial"]
    tested = [c for c in counted if c["status"] == "done" and c not in partly]
    missing = [c for c in counted if c["status"] != "done" or c in partly]
    waiting = [c for c in checks if c["status"] == "needs-input"]
    names = lambda items: ", ".join(label_of(c["key"]) for c in items)  # noqa: E731

    if not product_ready:
        state = "preparing"
    elif any(c["status"] == "running" for c in checks):
        state = "running"
    elif waiting:
        state = "waiting-you"
    elif not counted:
        state = "nothing"
    elif verdict in ("pass", "fail", "inconclusive"):
        state = verdict
    else:
        state = "inconclusive" if missing else "checking"
    failed = [c for c in checks if c["status"] == "failed"]
    shown = {"waiting-you": waiting, "fail": failed or tested}.get(state, missing)
    headline = cat["answer"][state].format_map(_Safe(names=names(shown), tested=len(tested), total=len(counted), missing=len(missing)))
    tone = {"pass": "success", "fail": "danger", "inconclusive": "warning", "waiting-you": "warning"}.get(state, "info")
    problems = [
        {"key": c["key"], "label": label_of(c["key"]), "guidance": c["guidance"]}
        for c in checks
        if c.get("guidance") and c["guidance"]["result"] != "na"
    ]
    return {
        "state": state,
        "tone": tone,
        "headline": headline,
        "verdict": verdict,
        "tested": [{"key": c["key"], "label": label_of(c["key"])} for c in tested],
        "notTested": problems,
        "action": next((p["guidance"]["action"] for p in problems if p["guidance"]["action"]), None),
    }


def readiness(product: Product, checks: list[dict[str, Any]], steps: list[dict[str, Any]], runs: dict[str, TestRun], has_login: bool) -> list[dict[str, Any]]:
    """The same short checklist for every kind of app: what is ready, and what the person must do."""
    cat = catalog()["readiness"]["rows"]
    by_key = {c["key"]: c for c in checks}
    step = {s["key"]: s for s in steps}
    rows: list[dict[str, Any]] = []

    def row(key: str, state: str, text_key: str, text: str | None = None, action: str | None = None) -> None:
        spec = cat[key]
        rows.append({"key": key, "label": spec["label"], "state": state, "text": text or spec.get(text_key, ""), "action": _action(action) if action else None})

    # 1. files
    if product.status == "ready":
        row("source", "ok", "ok")
    elif product.status == "failed":
        row("source", "action", "action", text=product.status_detail or None)
    else:
        row("source", "pending", "pending")
    if product.status != "ready":
        return rows

    needs_app = any(k in by_key and by_key[k]["status"] != "skipped" for k in ("ui", "api", "performance"))
    ui_run, api_run = runs.get("ui"), runs.get("api")

    # 2. app running
    if needs_app:
        build = step.get("build", {})
        status, detail = build.get("status"), build.get("detail") or ""
        if status == "done":
            row("build", "ok", "ok")
        elif status == "skipped" and "Live URL" in detail:
            row("build", "ok", "live")
        elif status == "active":
            row("build", "pending", "active")
        elif status == "failed":
            row("build", "action", "action", text=f"{cat['build']['action']} {detail}".strip(), action="sandbox")
        elif status == "blocked":
            row("build", "action", "docker", action="sandbox")
        elif product.sandbox is not None:
            row("build", "pending", "stopped", action="sandbox")
        else:
            row("build", "pending", "pending", action="sandbox")

        # 3. reachable (only said when there is evidence)
        tried = [r for r in (ui_run, api_run) if r is not None]
        if any("unreachable" in (r.status_detail or "").lower() for r in tried):
            row("reach", "action", "action", action="sandbox")
        elif (product.sandbox and product.sandbox.status == "running") or any(r.status in ("completed", "needs-input") for r in tried):
            row("reach", "ok", "ok")
        else:
            row("reach", "pending", "pending")

    # 4. sign-in
    if "ui" in by_key and by_key["ui"]["status"] != "skipped" or by_key.get("ui", {}).get("status") == "needs-input":
        if by_key["ui"]["status"] == "needs-input":
            row("access", "action", "action", action="answer")
        elif has_login:
            row("access", "ok", "ok")
        else:
            row("access", "optional", "optional", action="settings")

    # 5. server calls
    api = by_key.get("api")
    if api is not None and api["status"] != "skipped":
        g = api.get("guidance")
        if api["status"] == "done" or api["status"] == "running":
            row("api", "ok" if api["status"] == "done" else "pending", "ok" if api["status"] == "done" else "pending")
        elif g and g["result"] == "na":
            row("api", "na", "na", text=g["what"], action=(g["action"] or {}).get("kind"))
        elif g and g["result"] in ("blocked", "problem"):
            row("api", "action", "action", text=g["what"], action=(g["action"] or {}).get("kind"))
        else:
            row("api", "ok", "ok")

    # 6. phone
    d = product.discovery or {}
    st = (product.source_type or "").lower()
    is_mobile = mobile.is_mobile(d)
    if is_mobile or d.get("hybrid"):
        why = mobile.android_ui_blocker(product.source_type, d)
        if st == "apk":
            row("phone", "ok", "ok")
        elif st == "ipa" or (why and "iOS" in why):
            row("phone", "na", "ios")
        elif st == "aab":
            row("phone", "action", "aab")
        elif why is None:
            row("phone", "optional", "no-apk")
    return rows
