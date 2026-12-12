"""The release gate: builds the Passport for an assessment from stored records only.

Check results are judged by the fixed rules in `app/policy.py`. Exceptions never change a
check's result; they are passed to the release policy as separate data.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import policy
from ..config import settings
from ..models import Assessment, Product, ReleaseApproval, RiskException, TestResult, TestRun
from ..orchestration.schemas.state_schemas import CheckStateRecord, EvidenceProvenanceRecord, FindingRecord
from ..orchestration.state import create_initial_engineering_state
from ..testing import evidence
from .passport import ReleasePassport, generate_release_passport
from .policy_engine import POLICY_VERSION, evaluate_release_policy

RUNTIME_CHECKS = ("ui", "api", "performance")
_DOMAINS = {"security": "security", "deployment": "devops"}


def aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def finding_fingerprint(product_id: str, capability: str, code: str | None, name: str, location: str | None = None) -> str:
    """The same problem in a later run has the same fingerprint, so an exception still applies.
    A security finding includes where it is: an accepted risk covers that place only."""
    parts = [product_id, capability, code or "", name]
    if capability == "security":
        parts.append(location or "")
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def reduced_settings(capability: str, options: dict[str, Any] | None) -> list[str]:
    """Run settings that test less, or accept worse, than a normal run does."""
    from ..testing.service import OPTIONS, _auto_options  # late import: testing depends on the models

    model = OPTIONS.get(capability)
    if model is None:
        return []
    try:  # settings are read the way the tool reads them, so another spelling of a key is not missed
        used = model.model_validate(options or {}).model_dump(by_alias=True)
    except ValueError:
        return ["unreadable settings"]
    normal, auto = model().model_dump(by_alias=True), _auto_options().get(capability, {})

    off = {"security": ("code", "secrets", "dependencies", "config"), "api": ("securityAudit", "chainCalls"), "ui": ("explore", "journeys"), "deployment": ("dockerfileLint",)}
    chosen = {"api": ("excludePaths", "specUrl", "specPath"), "performance": ("paths",), "deployment": ("healthPaths",), "ui": ("goals",)}
    least = {
        "ui": ("maxPages", "maxDepth", "maxClicks", "maxSeconds", "maxJourneys", "maxSteps", "journeySeconds"),
        "api": ("maxExamples", "maxSeconds", "ratePerSecond"),
        "performance": ("users", "durationSeconds", "ratePerUser", "spawnRate"),
        "security": ("maxSeconds", "maxFindings"),
    }
    most = {"performance": ("p95Ms", "maxErrorRate")}

    # An automatic run's own settings always count, even where .env makes them smaller.
    found = [key for key in off.get(capability, ()) if used[key] is False and auto.get(key) is not False]
    found += [key for key in chosen.get(capability, ()) if used[key]]
    found += [key for key in least.get(capability, ()) if used[key] < min(normal[key], auto.get(key, normal[key]))]
    found += [key for key in most.get(capability, ()) if used[key] > normal[key]]
    if capability == "ui" and used["startPath"] != "/":
        found.append("startPath")
    if capability == "ui" and not (options or {}).get("crawl", True):  # the mobile screen crawl
        found.append("crawl")
    return found


def artifact_of(product: Product) -> str | None:
    """The digest of what would be released: the built image, or the uploaded mobile package."""
    if product.source_type in ("apk", "aab", "ipa"):
        return product.source_digest
    return product.sandbox.image_digest if product.sandbox else None


@dataclass
class GateResult:
    passport: ReleasePassport
    binding_hash: str
    approved: bool
    rejected: bool
    findings: list[dict[str, Any]]

    @property
    def releasable(self) -> bool:
        return self.passport.verdict == "pass" and self.approved and not self.rejected


def _latest_runs(db: Session, assessment_id: str) -> dict[str, TestRun]:
    runs = db.scalars(select(TestRun).where(TestRun.assessment_id == assessment_id).order_by(TestRun.created_at, TestRun.id)).all()
    return {run.capability: run for run in runs}


def _active_exceptions(db: Session, product_id: str) -> dict[str, RiskException]:
    now = datetime.now(UTC)
    rows = db.scalars(select(RiskException).where(RiskException.product_id == product_id, RiskException.status == "approved")).all()
    return {row.fingerprint: row for row in rows if aware(row.expires_at) > now}


def build_gate(db: Session, assessment: Assessment) -> GateResult:
    product = db.get(Product, assessment.product_id)
    if product is None:
        raise ValueError("The assessment's product no longer exists.")
    state = create_initial_engineering_state(
        workflow_run_id=f"wf_{assessment.id}",
        assessment_id=assessment.id,
        product_id=assessment.product_id,
        owner_id=assessment.owner_id or "usr_owner",
    )
    artifact = artifact_of(product)
    runs = _latest_runs(db, assessment.id)
    exceptions = _active_exceptions(db, product.id)
    # What the person chose, plus what every release needs: leaving a check out must not pass it.
    mandatory = list(dict.fromkeys([*(assessment.checks or []), *settings.release_required_checks]))

    check_states: dict[str, CheckStateRecord] = {}
    findings: list[FindingRecord] = []
    listed: list[dict[str, Any]] = []
    provenance: dict[str, EvidenceProvenanceRecord] = {}
    excepted_findings: list[str] = []
    excepted_checks: list[str] = []
    used_exceptions: dict[str, RiskException] = {}
    audited = verified = 0

    for capability in dict.fromkeys([*mandatory, *runs]):
        run = runs.get(capability)
        domain = _DOMAINS.get(capability, "qa")
        if run is None:
            check_id = f"chk_missing_{capability}_{assessment.id}"
            check_states[check_id] = CheckStateRecord(
                check_execution_id=check_id, capability=capability, subgraph=domain,
                status="planned", outcome="not-run", detail="This mandatory check has not run.",
            )  # fmt: skip
            continue

        check_id = f"chk_{run.id}"
        results = db.scalars(select(TestResult).where(TestResult.run_id == run.id)).all()
        judged = policy.evaluate_check(capability, capability, "ran", None, run, list(results), settings.policy_fail_severity)

        stale = None
        if not product.source_digest or run.source_digest != product.source_digest:
            stale = "It did not test the current source."
        elif capability in RUNTIME_CHECKS and (not artifact or run.artifact_digest != artifact):
            stale = "It did not test the current build."
        elif reduced := reduced_settings(capability, run.options):
            stale = f"It ran with reduced settings ({', '.join(reduced)}), so it does not count."

        blocking = []
        for result in results:
            if result.status != "failed":
                continue
            severity = policy.severity_of(result.severity)
            fingerprint = finding_fingerprint(product.id, capability, result.code, result.name, result.actual)
            finding_id = f"fnd_{result.id}"
            exception = exceptions.get(fingerprint)
            findings.append(
                FindingRecord(
                    finding_id=finding_id, source=run.tool or capability, severity=severity, title=result.name[:200],
                    description=(result.description or result.error or "Finding detected")[:2000], fingerprint=fingerprint,
                )  # fmt: skip
            )
            listed.append({"fingerprint": fingerprint, "capability": capability, "severity": severity, "title": result.name, "exceptionId": exception.id if exception else None})
            if exception:
                excepted_findings.append(finding_id)
                used_exceptions[exception.id] = exception
            if policy.at_or_above(severity, settings.policy_fail_severity):
                blocking.append(exception)

        if stale:
            status, outcome, detail = "blocked", "not-run", stale
        elif judged.outcome == "failed":
            status, outcome, detail = "done", "not-passed", judged.why
            # Excused only when the run finished cleanly and every blocking finding has its own exception.
            clean = run.status == "completed" and not any(r.status in policy.UNDECIDED for r in results)
            if clean and blocking and all(blocking):
                excepted_checks.append(capability)
        elif judged.outcome == "passed":
            status, outcome, detail = "done", "passed", judged.why
        else:
            status, outcome, detail = "blocked", "not-run", judged.why
        check_states[check_id] = CheckStateRecord(
            check_execution_id=check_id, capability=capability, subgraph=domain,
            status=status, outcome=outcome, run_id=run.id, detail=detail[:500],
        )  # fmt: skip

        for item in run.artifacts or []:
            audited += 1
            path = evidence.artifact_path(run.id, item["name"])
            if path is None or evidence.describe(path, item["kind"], item["label"])["sha256"] != item["sha256"]:
                continue
            verified += 1
            artifact_id = f"{run.id}/{item['name']}"
            provenance[artifact_id] = EvidenceProvenanceRecord(
                artifact_id=artifact_id, source_agent=run.tool or capability, source_check_id=check_id,
                sha256=item["sha256"], size_bytes=item["bytes"], storage_path=f"evidence/{artifact_id}",
            )  # fmt: skip

    binding = {
        "organization_id": product.organization_id,
        "project_id": product.project_id or product.id,
        "source_revision": product.repository_ref,
        "source_snapshot_digest": product.source_digest,
        "artifact_digest": artifact,
    }
    binding_hash = hashlib.sha256(
        json.dumps(
            {
                "assessment": assessment.id,
                "source": product.source_digest,
                "artifact": artifact,
                "policy": POLICY_VERSION,
                "runs": sorted(run.id for run in runs.values()),
                "exceptions": sorted(used_exceptions),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    approvals = db.scalars(
        select(ReleaseApproval)
        .where(ReleaseApproval.assessment_id == assessment.id, ReleaseApproval.binding_hash == binding_hash)
        .order_by(ReleaseApproval.created_at)
    ).all()

    state["check_states"] = check_states
    state["findings"] = findings
    state["evidence_provenance"] = provenance
    state["selected_domains"] = list(dict.fromkeys(c.subgraph for c in check_states.values()))
    state["sandbox"] = state["sandbox"].model_copy(update={"status": "ready" if artifact else "not_started"})
    state["approvals"] = {
        a.id: SimpleNamespace(approval_id=a.id, action="release", status="approved" if a.decision == "approve" else "rejected", decided_by=a.approver_id, decided_at=aware(a.created_at))
        for a in approvals
    }
    state["metadata"] = {
        "product_name": product.name,
        "mandatory_checks": mandatory,
        "release_binding": binding,
        "audit_report": {"audit_passed": audited == verified, "audited_artifacts_count": audited, "verified_hashes_count": verified},
        "excepted_findings": excepted_findings,
        "excepted_checks": excepted_checks,
        "exceptions": [
            {"id": e.id, "fingerprint": e.fingerprint, "rationale": e.rationale, "compensatingControl": e.compensating_control, "approvedBy": e.approved_by, "expiresAt": aware(e.expires_at).isoformat()}
            for e in used_exceptions.values()
        ],
    }

    passport = generate_release_passport(state, evaluate_release_policy(state), product_name=product.name)
    return GateResult(
        passport=passport,
        binding_hash=binding_hash,
        approved=any(a.decision == "approve" for a in approvals),
        rejected=any(a.decision == "reject" for a in approvals),
        findings=listed,
    )
