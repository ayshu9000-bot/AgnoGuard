"""Assessment History, Reproducibility, and Release Diff Engine.

Archives generated Release Passports, enables historical audit replay, and computes
comparative release diffs between assessment runs to detect regressions and improvements.
"""

from dataclasses import dataclass
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from .passport import ReleasePassport


class ReleaseDiff(BaseModel):
    """Comparative diff between two Release Passports (e.g. current vs baseline)."""

    model_config = ConfigDict(extra="forbid")

    baseline_passport_id: str
    target_passport_id: str
    score_delta: float = Field(description="Positive indicates improvement, negative indicates regression")
    grade_changed: bool
    baseline_grade: str
    target_grade: str
    verdict_changed: bool
    baseline_verdict: str
    target_verdict: str
    new_findings_count: int
    resolved_findings_count: int
    new_findings: list[dict[str, Any]] = Field(default_factory=list)
    resolved_findings: list[dict[str, Any]] = Field(default_factory=list)
    regressed: bool = False
    summary: str = ""


def compute_release_diff(baseline: ReleasePassport, target: ReleasePassport) -> ReleaseDiff:
    """Computes an exact comparative diff between two Release Passports."""
    baseline_fps = {f.fingerprint: f for f in baseline.findings}
    target_fps = {f.fingerprint: f for f in target.findings}

    new_fps = set(target_fps.keys()) - set(baseline_fps.keys())
    resolved_fps = set(baseline_fps.keys()) - set(target_fps.keys())

    new_findings_list = [target_fps[fp].model_dump() for fp in new_fps]
    resolved_findings_list = [baseline_fps[fp].model_dump() for fp in resolved_fps]

    score_delta = round(target.risk_score.composite_score - baseline.risk_score.composite_score, 1)
    grade_changed = baseline.risk_score.grade != target.risk_score.grade
    verdict_changed = baseline.verdict != target.verdict

    # Regression detected if composite score dropped significantly or new critical/high findings appeared
    new_crit_or_high = any(f["severity"] in ("critical", "high") for f in new_findings_list)
    regressed = (score_delta < -5.0) or (target.verdict == "fail" and baseline.verdict == "pass") or new_crit_or_high

    if regressed:
        summary = f"Regression detected: score shifted by {score_delta:+.1f} pts, {len(new_findings_list)} new finding(s) introduced."
    elif score_delta > 0 or resolved_findings_list:
        summary = f"Quality improved: score shifted by {score_delta:+.1f} pts, {len(resolved_findings_list)} finding(s) resolved."
    else:
        summary = f"Release stable: score unchanged ({target.risk_score.composite_score:.1f}/100, Grade {target.risk_score.grade})."

    return ReleaseDiff(
        baseline_passport_id=baseline.passport_id,
        target_passport_id=target.passport_id,
        score_delta=score_delta,
        grade_changed=grade_changed,
        baseline_grade=baseline.risk_score.grade,
        target_grade=target.risk_score.grade,
        verdict_changed=verdict_changed,
        baseline_verdict=baseline.verdict,
        target_verdict=target.verdict,
        new_findings_count=len(new_findings_list),
        resolved_findings_count=len(resolved_findings_list),
        new_findings=new_findings_list,
        resolved_findings=resolved_findings_list,
        regressed=regressed,
        summary=summary,
    )
