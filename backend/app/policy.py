"""The policy engine: fixed rules that turn check results into a verdict. No AI is involved.

Nothing passes by default. A check only counts as passed when its run completed and produced
results, with nothing failing at or above the fail level and nothing left undecided. Checks that
were blocked, errored, cancelled, never ran or don't apply never count as passed.
"""

from dataclasses import dataclass, field
from typing import Any, Literal

SEVERITIES = ("critical", "high", "medium", "low", "info")
Verdict = Literal["pass", "fail", "inconclusive"]
Outcome = Literal["passed", "failed", "incomplete", "not-tested", "not-applicable"]

# Result statuses that mean "tried, but couldn't decide": they keep a check from passing.
UNDECIDED = {"error", "blocked", "inconclusive"}
# Result statuses that mean "this part didn't apply": listed, but they don't block a pass.
NOT_COVERED = {"skipped", "unsupported"}

RULES = (
    "A check fails when it has a failed result at or above the fail level. A failed result without a severity counts as high.",
    "A check is incomplete when its run ended with an error, was blocked or cancelled, left results undecided (error, blocked, inconclusive), or produced no passed or failed results.",
    "A check that never ran is not tested. A check that doesn't apply to this product is not applicable. Neither counts as passed.",
    "Verdict: FAIL if any check failed. Otherwise INCONCLUSIVE if any check is incomplete or not tested, or if no check passed. Otherwise PASS.",
    "Failed results below the fail level are reported as findings but don't fail the verdict.",
)


def severity_of(result_severity: str | None) -> str:
    s = (result_severity or "").lower()
    return s if s in SEVERITIES else "high"  # unknown: treat as serious, never as harmless


def at_or_above(severity: str, level: str) -> bool:
    return SEVERITIES.index(severity) <= SEVERITIES.index(level)


@dataclass
class CheckVerdict:
    key: str
    label: str
    outcome: Outcome
    why: str
    run_id: str | None = None
    counts: dict[str, int] = field(default_factory=dict)  # result status -> number
    blocking: int = 0  # failed results at or above the fail level
    warnings: int = 0  # failed results below it


@dataclass
class PolicyResult:
    verdict: Verdict
    reasons: list[str]
    checks: list[CheckVerdict]
    fail_at: str


def evaluate_check(key: str, label: str, state: str, reason: str | None, run: Any | None, results: list[Any], fail_at: str) -> CheckVerdict:
    """`state` is the assessment's check status; `run` the latest run of the check (or None)."""
    if state == "skipped":
        return CheckVerdict(key, label, "not-applicable", reason or "Doesn't apply")
    if run is None:
        return CheckVerdict(key, label, "not-tested", reason or "Not run")

    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    failed = [r for r in results if r.status == "failed"]
    blocking = sum(1 for r in failed if at_or_above(severity_of(r.severity), fail_at))
    cv = CheckVerdict(key, label, "passed", "", run.id, counts, blocking, len(failed) - blocking)

    # A definite problem fails the check even when the run didn't finish cleanly.
    if blocking:
        cv.outcome, cv.why = "failed", f"{blocking} finding{'s' if blocking > 1 else ''} at {fail_at} or above"
        return cv
    if run.status != "completed":
        cv.outcome = "not-tested" if not results else "incomplete"
        cv.why = {"error": "Tool error", "blocked": "Blocked", "cancelled": "Cancelled"}.get(run.status, "Didn't finish")
        if run.status_detail and run.status_detail not in cv.why:
            cv.why += f": {run.status_detail}"
        return cv
    undecided = sum(counts.get(s, 0) for s in UNDECIDED)
    if undecided:
        cv.outcome, cv.why = "incomplete", f"{undecided} result{'s' if undecided > 1 else ''} undecided"
        return cv
    if not counts.get("passed") and not failed:
        cv.outcome, cv.why = "incomplete", "No results"
        return cv
    cv.why = f"{cv.warnings} lower finding{'s' if cv.warnings != 1 else ''}" if cv.warnings else "No problems found"
    return cv


def decide(checks: list[CheckVerdict], fail_at: str) -> PolicyResult:
    failed = [c for c in checks if c.outcome == "failed"]
    open_ = [c for c in checks if c.outcome in ("incomplete", "not-tested")]
    passed = [c for c in checks if c.outcome == "passed"]
    if failed:
        verdict: Verdict = "fail"
        reasons = [f"{c.label} failed: {c.why}." for c in failed]
    elif open_:
        verdict = "inconclusive"
        reasons = [f"{c.label} {'is incomplete' if c.outcome == 'incomplete' else 'was not tested'}: {c.why}." for c in open_]
    elif not passed:
        verdict = "inconclusive"
        reasons = ["No check applied to this product, so nothing was proven."]
    else:
        verdict = "pass"
        reasons = [f"All {len(passed)} check{'s' if len(passed) > 1 else ''} that apply passed."]
    skipped = [c for c in checks if c.outcome == "not-applicable"]
    if skipped and passed:
        reasons.append("Not applicable: " + ", ".join(f"{c.label} ({c.why})" for c in skipped) + ".")
    return PolicyResult(verdict, reasons, checks, fail_at)
