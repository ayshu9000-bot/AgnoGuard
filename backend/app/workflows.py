"""Workflows: the order of an assessment's checks, which are on, and simple conditions.

A workflow is a list of steps, one per check of the assessment:

    {"capability": "performance", "enabled": true, "options": {}, "runIf": {"after": "api", "result": "passed"}}

Only these fields exist: no commands, no custom code. Options go through the same models and hard
limits as a manual run. `runIf` can only point at an earlier step. The orchestrator (testing.service.
autorun) follows the workflow; the verdict is still decided by fixed rules (policy.py), never here.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import policy
from .config import settings
from .models import Assessment, TestResult, TestRun

CAPABILITIES = ("ui", "api", "performance", "security", "deployment")
# The default order. Security is last: it needs no app, so it never delays the others.
DEFAULT_ORDER = ("api", "ui", "performance", "deployment", "security")


class RunIf(BaseModel):
    model_config = ConfigDict(extra="forbid")
    after: Literal["ui", "api", "performance", "security", "deployment"]
    # passed: the earlier check passed. not-passed: it failed, was incomplete, or didn't finish.
    result: Literal["passed", "not-passed"]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    capability: Literal["ui", "api", "performance", "security", "deployment"]
    enabled: bool = True
    options: dict[str, Any] = Field(default_factory=dict)
    run_if: RunIf | None = Field(default=None, alias="runIf")


class WorkflowError(ValueError):
    pass


def default_steps(checks: list[str]) -> list[dict[str, Any]]:
    return [{"capability": c, "enabled": True, "options": {}, "runIf": None} for c in DEFAULT_ORDER if c in checks]


def steps_of(assessment: Assessment) -> list[dict[str, Any]]:
    """The saved workflow, or the default one. Checks added later (never happens today) are appended."""
    saved = assessment.workflow
    if not saved:
        return default_steps(list(assessment.checks))
    have = {s["capability"] for s in saved}
    return [*saved, *default_steps([c for c in assessment.checks if c not in have])]


def _label(capability: str) -> str:
    from .assessments import CHECKS  # late import: assessments uses this module

    return CHECKS[capability][0]


def validate(raw: Any, checks: list[str], ran: set[str]) -> list[dict[str, Any]]:
    """Check a proposed workflow; return it in its stored shape. Raises WorkflowError with a plain message."""
    from .testing.service import OPTIONS, effective_options  # late import: testing depends on this module

    if not isinstance(raw, list) or not raw:
        raise WorkflowError("Add at least one step.")
    if len(raw) > len(CAPABILITIES):
        raise WorkflowError("Too many steps.")
    steps: list[Step] = []
    for item in raw:
        try:
            steps.append(Step.model_validate(item))
        except ValidationError as exc:
            err = exc.errors()[0]
            raise WorkflowError(f"Step {len(steps) + 1}: {err['msg']}") from exc
    caps = [s.capability for s in steps]
    if len(set(caps)) != len(caps):
        raise WorkflowError("Each check can appear once.")
    if set(caps) != set(checks):
        missing = set(checks) - set(caps)
        extra = set(caps) - set(checks)
        raise WorkflowError(f"Steps must match the assessment's checks ({'missing ' + _label(sorted(missing)[0]) if missing else 'not in this assessment: ' + _label(sorted(extra)[0])}).")
    out: list[dict[str, Any]] = []
    for i, s in enumerate(steps):
        if s.capability in ran and not s.enabled:
            raise WorkflowError(f"{_label(s.capability)} already ran; it can't be turned off.")
        try:  # checked as they will really run: the .env defaults plus this step's own options
            OPTIONS[s.capability].model_validate(effective_options(s.capability, s.options))
        except ValidationError as exc:
            raise WorkflowError(f"{_label(s.capability)}: {exc.errors()[0]['msg'].replace('Value error, ', '')}") from exc
        except ValueError as exc:
            raise WorkflowError(f"{_label(s.capability)}: {exc}") from exc
        if s.run_if is not None:
            earlier = caps[:i]
            if s.run_if.after not in earlier:
                raise WorkflowError(f"{_label(s.capability)}: 'run if' must point at a check above it.")
            if not next(x for x in steps if x.capability == s.run_if.after).enabled:
                raise WorkflowError(f"{_label(s.capability)}: 'run if' points at {_label(s.run_if.after)}, which is turned off.")
        out.append({"capability": s.capability, "enabled": s.enabled, "options": dict(s.options), "runIf": s.run_if.model_dump() if s.run_if else None})
    return out


def needs_approval(capability: str, options: dict[str, Any]) -> bool:
    """True when this step can't start by itself (state-changing requests, form submits, heavy load)."""
    from .testing.service import OPTIONS, effective_options

    opts = OPTIONS[capability].model_validate(effective_options(capability, options))
    return bool(opts.needs_approval()) if hasattr(opts, "needs_approval") else bool(getattr(opts, "allow_state_changing", False))


def _latest_runs(db: Session, assessment: Assessment) -> dict[str, TestRun]:
    runs = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment.id).order_by(TestRun.created_at.desc())).all()
    out: dict[str, TestRun] = {}
    for r in runs:
        out.setdefault(r.capability, r)
    return out


def result_of(db: Session, capability: str, run: TestRun | None) -> str | None:
    """'passed', 'not-passed', or None while the check hasn't finished. Same rules as the verdict."""
    if run is None or run.status in ("queued", "running"):
        return None
    results = db.scalars(select(TestResult).where(TestResult.run_id == run.id)).all()
    cv = policy.evaluate_check(capability, capability, "done", None, run, list(results), settings.policy_fail_severity)
    return "passed" if cv.outcome == "passed" else "not-passed"


def plan(db: Session, assessment: Assessment, runs: dict[str, TestRun] | None = None) -> list[dict[str, Any]]:
    """Each step in order, with what happens next: ran, go, wait, skip.

    skip: turned off, or its condition isn't met. wait: its condition is about a check that hasn't
    finished. go: nothing stands in the way (it still needs the app to be reachable)."""
    runs = _latest_runs(db, assessment) if runs is None else runs
    steps = steps_of(assessment)
    by_cap = {s["capability"]: s for s in steps}
    out = []
    for s in steps:
        cap, cond = s["capability"], s.get("runIf")
        item = {**s, "next": "go", "reason": None}
        if cap in runs:
            item["next"] = "ran"
        elif not s["enabled"]:
            item["next"], item["reason"] = "skip", "Turned off"
        elif cond:
            ref = by_cap.get(cond["after"])
            outcome = result_of(db, cond["after"], runs.get(cond["after"])) if ref and ref["enabled"] else "not-run"
            want = cond["result"]
            if outcome is None:
                item["next"], item["reason"] = "wait", f"Waiting for {_label(cond['after'])}"
            elif outcome == "not-run" or outcome != want:
                item["next"] = "skip"
                item["reason"] = f"Runs only if {_label(cond['after'])} {'passed' if want == 'passed' else 'did not pass'}"
        out.append(item)
    return out
