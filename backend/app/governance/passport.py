"""Cryptographically Signed Release Passport for AgnoGuard.

Generates immutable, portable, tamper-evident release certificates containing
evidence chains, multi-dimensional risk scores, policy compliance, and digital HMAC signatures.
"""

from datetime import UTC, datetime
import hashlib
import hmac
import json
import logging
import re
import uuid
import base64
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from ..config import settings
from .policy_engine import PolicyEvaluationResult
from .scoring import RiskScoreBreakdown
from ..orchestration.state import EngineeringState

log = logging.getLogger("agnoguard.governance.passport")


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
    signing_key_id: str = "legacy-unversioned"
    workflow_run_id: str
    assessment_id: str
    product_id: str
    organization_id: str | None = None
    project_id: str | None = None
    source_revision: str | None = None
    source_snapshot_digest: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    artifact_digest: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    product_name: str
    issuer: str = "AgnoGuard Autonomous Release Assurance Engine"
    generated_at: str
    verdict: Literal["pass", "fail", "inconclusive"]
    policy_profile: str
    policy_version: str = "legacy-unversioned"
    verdict_reasons: list[str] = Field(default_factory=list)
    risk_score: RiskScoreBreakdown
    evidence_chain_root: str = Field(..., description="Merkle root SHA-256 over all verified evidence artifacts")
    evidence_manifest: list[PassportEvidenceItem] = Field(default_factory=list)
    checks: list[PassportCheckItem] = Field(default_factory=list)
    findings: list[PassportFindingItem] = Field(default_factory=list)
    approvals: list[PassportApprovalItem] = Field(default_factory=list)
    exceptions: list[dict[str, str]] = Field(default_factory=list)
    signature: str = Field(..., description="HMAC-SHA256 signature certifying provenance and tamper-evidence")


def _compute_evidence_chain_root(evidence_manifest: list[PassportEvidenceItem]) -> str:
    """Computes a deterministic SHA-256 root digest over all verified artifact hashes."""
    if not evidence_manifest:
        return hashlib.sha256(b"empty_evidence_chain").hexdigest()

    sorted_hashes = sorted(item.sha256.lower() for item in evidence_manifest)
    combined = ":".join(sorted_hashes)
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


class PassportSigningError(RuntimeError):
    """Signing cannot proceed because trusted key configuration is unavailable or invalid."""


def _signing_keyring() -> tuple[dict[str, bytes], str]:
    """Load a configured HMAC key ring. No file or public-key fallback is trusted."""
    configured = settings.passport_signing_keys
    active_id = (settings.passport_signing_active_key_id or "").strip()
    configured_value = configured.get_secret_value().strip() if configured is not None else ""
    if not configured_value or not active_id:
        raise PassportSigningError("Release Passport signing keys are not configured.")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", active_id):
        raise PassportSigningError("The active Release Passport key ID is invalid.")
    try:
        raw_keys = json.loads(configured_value)
    except (TypeError, ValueError) as exc:
        raise PassportSigningError("Release Passport signing key configuration is not valid JSON.") from exc
    if not isinstance(raw_keys, dict) or not raw_keys:
        raise PassportSigningError("Release Passport signing key configuration must be a non-empty key map.")

    keys: dict[str, bytes] = {}
    for key_id, encoded in raw_keys.items():
        if not isinstance(key_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", key_id):
            raise PassportSigningError("A Release Passport key ID is invalid.")
        if not isinstance(encoded, str):
            raise PassportSigningError(f"Release Passport key '{key_id}' is not base64 text.")
        try:
            key = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise PassportSigningError(f"Release Passport key '{key_id}' is not valid base64.") from exc
        if len(key) < 32:
            raise PassportSigningError(f"Release Passport key '{key_id}' must decode to at least 32 bytes.")
        keys[key_id] = key
    if active_id not in keys:
        raise PassportSigningError("The active Release Passport key ID is missing from the configured key ring.")
    return keys, active_id


def _canonical_passport_bytes(passport_dict: dict[str, Any]) -> bytes:
    """Produces canonical JSON serialization excluding signature for verification."""
    payload = {k: v for k, v in passport_dict.items() if k != "signature"}
    # Sort keys for deterministic bytes representation
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_passport_payload(passport_dict: dict[str, Any]) -> str:
    """Signs a Passport with the configured active key or its explicit key ID."""
    data = _canonical_passport_bytes(passport_dict)
    keys, active_id = _signing_keyring()
    key_id = passport_dict.get("signing_key_id") or active_id
    key = keys.get(key_id)
    if key is None:
        raise PassportSigningError(f"No trusted verification key is configured for key ID '{key_id}'.")
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def verify_release_passport(passport: ReleasePassport | dict[str, Any]) -> tuple[bool, str]:
    """Verifies cryptographic signature and evidence chain root of a Release Passport.

    Returns (is_valid, message).
    """
    # Exclude defaults so a pre-versioned stored Passport can still be verified against the
    # exact payload it signed. New Passports explicitly set policy_version and include it.
    raw_dict = passport.model_dump(exclude_unset=True) if isinstance(passport, ReleasePassport) else dict(passport)
    sig = raw_dict.get("signature")
    if not sig:
        return False, "Passport is missing cryptographic signature."

    # Verify signature
    if not raw_dict.get("signing_key_id") or raw_dict.get("signing_key_id") == "legacy-unversioned":
        return False, "Passport is missing a trusted signing key ID."
    try:
        expected_sig = sign_passport_payload(raw_dict)
    except PassportSigningError as exc:
        return False, str(exc)
    if not hmac.compare_digest(sig, expected_sig):
        return False, "Digital signature verification failed: passport content has been altered or forged."

    # Verify evidence chain root matches manifest
    manifest_items = [
        PassportEvidenceItem.model_validate(e) for e in raw_dict.get("evidence_manifest", [])
    ]
    expected_root = _compute_evidence_chain_root(manifest_items)
    if raw_dict.get("evidence_chain_root") != expected_root:
        return False, "Evidence chain root mismatch: artifact manifest has been tampered with."

    if raw_dict.get("verdict") == "pass":
        required_binding = ("organization_id", "project_id", "source_snapshot_digest", "artifact_digest", "policy_version")
        missing = [key for key in required_binding if not raw_dict.get(key)]
        if missing:
            return False, "Eligible Passport is missing release binding fields: " + ", ".join(missing) + "."
        for key in ("source_snapshot_digest", "artifact_digest"):
            if not re.fullmatch(r"[A-Fa-f0-9]{64}", str(raw_dict[key])):
                return False, f"Eligible Passport has an invalid {key} SHA-256 digest."

    log.info(
        "Release Passport verified",
        extra={"passport_id": raw_dict.get("passport_id"), "signing_key_id": raw_dict.get("signing_key_id"), "verdict": raw_dict.get("verdict")},
    )
    return True, "Release Passport signature, key ID, and evidence chain root verified successfully."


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
    release_binding = state.get("metadata", {}).get("release_binding") or {}
    _, active_key_id = _signing_keyring()

    unsigned_payload = {
        "passport_id": passport_id,
        "signing_key_id": active_key_id,
        "workflow_run_id": state.get("workflow_run_id", ""),
        "assessment_id": state.get("assessment_id", ""),
        "product_id": state.get("product_id", ""),
        "organization_id": release_binding.get("organization_id"),
        "project_id": release_binding.get("project_id"),
        "source_revision": release_binding.get("source_revision"),
        "source_snapshot_digest": release_binding.get("source_snapshot_digest"),
        "artifact_digest": release_binding.get("artifact_digest"),
        "product_name": resolved_product_name,
        "issuer": "AgnoGuard Autonomous Release Assurance Engine",
        "generated_at": now_iso,
        "verdict": evaluation.verdict,
        "policy_profile": evaluation.profile_name,
        "policy_version": evaluation.policy_version,
        "verdict_reasons": evaluation.reasons,
        "risk_score": evaluation.risk_score.model_dump(),
        "evidence_chain_root": chain_root,
        "evidence_manifest": [m.model_dump() for m in manifest],
        "checks": [c.model_dump() for c in checks],
        "findings": [f.model_dump() for f in findings],
        "approvals": [a.model_dump() for a in approvals],
        "exceptions": (state.get("metadata") or {}).get("exceptions") or [],
    }

    sig = sign_passport_payload(unsigned_payload)
    unsigned_payload["signature"] = sig

    log.info(
        "Release Passport signed",
        extra={"passport_id": passport_id, "signing_key_id": active_key_id, "policy_version": evaluation.policy_version, "verdict": evaluation.verdict},
    )

    return ReleasePassport.model_validate(unsigned_payload)
