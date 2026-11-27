"""Cryptographically Signed Release Passport for AgnoGuard.

Generates immutable, portable, tamper-evident release certificates containing
evidence chains, multi-dimensional risk scores, policy compliance, and digital HMAC signatures.
"""

from datetime import UTC, datetime
import hashlib
import hmac
import json
import uuid
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from ..config import settings
from .policy_engine import PolicyEvaluationResult
from .scoring import RiskScoreBreakdown
from ..orchestration.state import EngineeringState


class PassportEvidenceItem(BaseModel):
    artifact_id: str
    source_agent: str
    sha256: str
    size_bytes: int
    content_type: str


class PassportCheckItem(BaseModel):
    check_execution_id: str
    capability: str
    subgraph: str
    status: str
    outcome: str | None = None
    detail: str | None = None


class PassportFindingItem(BaseModel):
    finding_id: str
    source: str
    severity: str
    title: str
    fingerprint: str


class PassportApprovalItem(BaseModel):
    approval_id: str
    action: str
    status: str
    decided_by: str | None = None
    decided_at: str | None = None


class ReleasePassport(BaseModel):
    """Immutable, cryptographically verifiable release assurance certificate."""

    model_config = ConfigDict(extra="forbid")

    passport_id: str = Field(..., description="Unique passport identifier, e.g. psp_01...")
    workflow_run_id: str
    assessment_id: str
    product_id: str
    product_name: str
    issuer: str = "AgnoGuard Autonomous Release Assurance Engine"
    generated_at: str
    verdict: Literal["pass", "fail", "inconclusive"]
    policy_profile: str
    verdict_reasons: list[str] = Field(default_factory=list)
    risk_score: RiskScoreBreakdown
    evidence_chain_root: str = Field(..., description="Merkle root SHA-256 over all verified evidence artifacts")
    evidence_manifest: list[PassportEvidenceItem] = Field(default_factory=list)
    checks: list[PassportCheckItem] = Field(default_factory=list)
    findings: list[PassportFindingItem] = Field(default_factory=list)
    approvals: list[PassportApprovalItem] = Field(default_factory=list)
    signature: str = Field(..., description="HMAC-SHA256 signature certifying provenance and tamper-evidence")


def _compute_evidence_chain_root(evidence_manifest: list[PassportEvidenceItem]) -> str:
    """Computes a deterministic SHA-256 root digest over all verified artifact hashes."""
    if not evidence_manifest:
        return hashlib.sha256(b"empty_evidence_chain").hexdigest()

    sorted_hashes = sorted(item.sha256.lower() for item in evidence_manifest)
    combined = ":".join(sorted_hashes)
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


def _get_signing_key() -> bytes:
    """Retrieves server signing secret key from settings.secret_key_file or fallback."""
    try:
        path = settings.secret_key_file
        if path.exists():
            return path.read_bytes().strip()
    except Exception:
        pass
    return b"agnoguard_default_provenance_secret_key_v1"


def _canonical_passport_bytes(passport_dict: dict[str, Any]) -> bytes:
    """Produces canonical JSON serialization excluding signature for verification."""
    payload = {k: v for k, v in passport_dict.items() if k != "signature"}
    # Sort keys for deterministic bytes representation
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_passport_payload(passport_dict: dict[str, Any]) -> str:
    """Signs passport payload using HMAC-SHA256."""
    data = _canonical_passport_bytes(passport_dict)
    key = _get_signing_key()
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def verify_release_passport(passport: ReleasePassport | dict[str, Any]) -> tuple[bool, str]:
    """Verifies cryptographic signature and evidence chain root of a Release Passport.

    Returns (is_valid, message).
    """
    raw_dict = passport.model_dump() if isinstance(passport, ReleasePassport) else dict(passport)
    sig = raw_dict.get("signature")
    if not sig:
        return False, "Passport is missing cryptographic signature."

    # Verify signature
    expected_sig = sign_passport_payload(raw_dict)
    if not hmac.compare_digest(sig, expected_sig):
        return False, "Digital signature verification failed: passport content has been altered or forged."

    # Verify evidence chain root matches manifest
    manifest_items = [
        PassportEvidenceItem.model_validate(e) for e in raw_dict.get("evidence_manifest", [])
    ]
    expected_root = _compute_evidence_chain_root(manifest_items)
    if raw_dict.get("evidence_chain_root") != expected_root:
        return False, "Evidence chain root mismatch: artifact manifest has been tampered with."

    return True, "Release Passport signature and evidence chain root verified successfully."


def generate_release_passport(
    state: EngineeringState,
    evaluation: PolicyEvaluationResult,
    product_name: str | None = None,
) -> ReleasePassport:
    """Generates and cryptographically signs a ReleasePassport from state and policy evaluation."""
    passport_id = f"psp_{uuid.uuid4().hex[:12]}"
    now_iso = datetime.now(UTC).isoformat()

    # Evidence Manifest
    provenance = state.get("evidence_provenance", {})
    manifest = [
        PassportEvidenceItem(
            artifact_id=rec.artifact_id,
            source_agent=rec.source_agent,
            sha256=rec.sha256,
            size_bytes=rec.size_bytes,
            content_type=rec.content_type,
        )
        for rec in provenance.values()
    ]
    chain_root = _compute_evidence_chain_root(manifest)

    # Checks
    check_states = state.get("check_states", {})
    checks = [
        PassportCheckItem(
            check_execution_id=c.check_execution_id,
            capability=c.capability,
            subgraph=c.subgraph,
            status=c.status,
            outcome=c.outcome,
            detail=c.detail,
        )
        for c in check_states.values()
    ]

    # Findings
    findings_records = state.get("findings", [])
    findings = [
        PassportFindingItem(
            finding_id=f.finding_id,
            source=f.source,
            severity=f.severity,
            title=f.title,
            fingerprint=f.fingerprint,
        )
        for f in findings_records[:50]
    ]

    # Approvals
    approvals_records = state.get("approvals", {})
    approvals = [
        PassportApprovalItem(
            approval_id=a.approval_id,
            action=a.action,
            status=a.status,
            decided_by=a.decided_by,
            decided_at=a.decided_at.isoformat() if a.decided_at else None,
        )
        for a in approvals_records.values()
    ]

    resolved_product_name = product_name or state.get("metadata", {}).get("product_name") or f"Product {state.get('product_id')}"

    unsigned_payload = {
        "passport_id": passport_id,
        "workflow_run_id": state.get("workflow_run_id", ""),
        "assessment_id": state.get("assessment_id", ""),
        "product_id": state.get("product_id", ""),
        "product_name": resolved_product_name,
        "issuer": "AgnoGuard Autonomous Release Assurance Engine",
        "generated_at": now_iso,
        "verdict": evaluation.verdict,
        "policy_profile": evaluation.profile_name,
        "verdict_reasons": evaluation.reasons,
        "risk_score": evaluation.risk_score.model_dump(),
        "evidence_chain_root": chain_root,
        "evidence_manifest": [m.model_dump() for m in manifest],
        "checks": [c.model_dump() for c in checks],
        "findings": [f.model_dump() for f in findings],
        "approvals": [a.model_dump() for a in approvals],
    }

    sig = sign_passport_payload(unsigned_payload)
    unsigned_payload["signature"] = sig

    return ReleasePassport.model_validate(unsigned_payload)
