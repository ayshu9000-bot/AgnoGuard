"""How much of the app a UI run really reached, and one honest outcome for it.

A UI run that finishes is not a UI run that tested the app: one opened screen and two guided tests that never
ran would otherwise look like a pass. This builds the coverage record (what was opened, what was not, and
why) and the outcome: passed, failed, inconclusive or partially tested. The sentences come from the message
catalog (guidance_messages.json), so they are plain words and can be changed there.
"""

from typing import Any

from .. import guidance


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return ""


def _say(template: str, **values: Any) -> str:
    return template.format_map(_Safe(**values))


def _journey_facts(records: list[dict[str, Any]]) -> dict[str, Any]:
    """How many guided tests were planned, how many really took a step, and why the others did not."""
    ran, reasons = 0, []
    for r in records:
        agent = r.get("agent") or {}
        steps = int(agent.get("steps") or 0) if r.get("engine") == "browser-use" else len(r.get("steps") or [])
        if steps > 0:
            ran += 1
        else:
            why = str(agent.get("error") or r.get("note") or "").strip()
            if why and why not in reasons:
                reasons.append(why)
    return {"planned": len(records), "ran": ran, "reasons": reasons}


def build(
    data: dict[str, Any],
    records: list[dict[str, Any]],
    journeys_wanted: bool,
    journeys_enabled: bool,
    journey_note: str | None,
    login_gap: bool,
) -> dict[str, Any]:
    """The coverage record of one UI run. `data` is the crawler's results.json."""
    cat = guidance.catalog()["coverage"]
    pages = data.get("pages") or []
    skipped = data.get("skipped") or {}
    opened = [{"path": str(p.get("path") or "/"), "title": p.get("title"), "status": p.get("status"), "interactive": int(p.get("interactive") or 0), "links": int(p.get("links") or 0)} for p in pages if not p.get("error")]
    interactive = sum(o["interactive"] for o in opened)
    gaps: list[dict[str, str]] = []

    def gap(code: str, **values: Any) -> None:
        gaps.append({"code": code, "text": _say(cat["gaps"][code], **values)})

    explore = data.get("explore") or {}
    if len(opened) == 1 and interactive > 0 and not data.get("explored"):  # one screen, controls nobody opened (even if it links to other sites)
        gap("only-first-screen", interactive=interactive)
    if explore.get("left"):
        gap("clicks-left", count=explore["left"])
    if login_gap:
        gap("signed-in-not-tested")
    facts = _journey_facts(records)
    if journeys_wanted and not journeys_enabled:
        gap("journeys-off", reason=journey_note or "")
    elif facts["planned"] and facts["ran"] < facts["planned"]:
        gap("journeys-did-not-run", planned=facts["planned"], ran=facts["ran"], reason=" ".join(facts["reasons"][:1]))
    elif journeys_wanted and journeys_enabled and not facts["planned"] and journey_note:
        gap("journeys-off", reason=journey_note)
    if data.get("stoppedBy") in ("maxPages", "time") and skipped.get("overLimit"):
        gap("pages-over-limit", count=skipped["overLimit"], limit="page limit" if data["stoppedBy"] == "maxPages" else "time limit")

    notes: list[str] = []
    if explore.get("clicked"):
        notes.append(_say(cat["explored"], clicked=explore["clicked"], screens=explore.get("newScreens", 0)))
    if explore.get("leftAlone"):
        notes.append(_say(cat["notClicked"], items=", ".join(f"{x['text']} ({x['why']})" for x in explore["leftAlone"][:8])))
    screens = ", ".join(f"{o['path']}" + (f" ({o['title']})" if o["title"] else "") for o in opened[:10])
    return {
        "opened": opened,
        "interactiveSeen": interactive,
        "journeys": facts,
        "gaps": gaps,
        "level": "partial" if gaps else "full",
        "openedText": _say(cat["opened"], count=len(opened), screens=screens) if opened else cat["none"],
        "levelText": cat["levels"]["partial" if gaps else "full"],
        "notes": notes,
        "explore": explore or None,
    }


def outcome(results: list[Any], coverage: dict[str, Any]) -> str:
    """passed | failed | inconclusive | partial. Never a pass just because the tool finished."""
    real = [r for r in results if r.name != "Coverage"]
    if any(r.status in ("failed", "error") for r in real):
        return "failed"
    if not any(r.status == "passed" for r in real):
        return "inconclusive"
    if coverage["gaps"] or any(r.status in ("blocked", "inconclusive") for r in real):
        return "partial"
    return "passed"


def result(coverage: dict[str, Any]) -> Any:
    """The 'Coverage' result shown on the run: passed when nothing was missed, inconclusive when something was."""
    from .adapters.base import ResultData

    lines = [coverage["openedText"], coverage["levelText"]] + [f"- {g['text']}" for g in coverage["gaps"]] + list(coverage.get("notes") or [])
    return ResultData(
        name="Coverage",
        status="inconclusive" if coverage["gaps"] else "passed",
        code="UI-COVERAGE",
        description="\n".join(lines),
        expected="Every screen that could be reached was opened and every planned guided test ran",
        actual=" ".join(g["text"] for g in coverage["gaps"]) or coverage["levelText"],
    )
