"""Reducers for LangGraph shared EngineeringState.

Enforces deterministic conflict resolution, parallel merge safety, integrity verification,
and immutable history preservation.
"""

from copy import deepcopy
from typing import Any, Mapping

from .schemas.state_schemas import (
    AgentExecutionRecord,
    ApprovalRequestRecord,
    CheckStateRecord,
    CollaborationHandoffRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
    RemediationRecommendationRecord,
)


class EvidenceCollisionError(ValueError):
    """Raised when evidence provenance integrity check fails due to SHA-256 or size mismatch."""

    pass


class ReducerUpdateError(ValueError):
    """Raised when an update payload fails validation during state reduction."""

    pass


def merge_check_states(
    current: dict[str, CheckStateRecord] | None,
    updates: dict[str, CheckStateRecord | dict[str, Any]]
    | list[CheckStateRecord | dict[str, Any]]
    | None,
) -> dict[str, CheckStateRecord]:
    """Merges check execution records keyed by unique check_execution_id.
    
    Preserves existing execution records and merges updates to the same execution ID.
    Never overwrites unrelated check states from parallel branches.
    """
    out: dict[str, CheckStateRecord] = deepcopy(current) if current else {}
    if not updates:
        return out

    items: list[CheckStateRecord | dict[str, Any]]
    if isinstance(updates, Mapping):
        items = list(updates.values())
    elif isinstance(updates, list):
        items = updates
    else:
        raise ReducerUpdateError(f"Unsupported updates type for check_states: {type(updates)}")

    for item in items:
        if isinstance(item, dict):
            record = CheckStateRecord.model_validate(item)
        elif isinstance(item, CheckStateRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid check state item: {item}")

        exec_id = record.check_execution_id
        if exec_id in out:
            # Preserve started_at if not present in new record
            prev = out[exec_id]
            merged_dict = prev.model_dump()
            incoming_dict = record.model_dump(exclude_unset=True)
            merged_dict.update(incoming_dict)
            if prev.started_at and not incoming_dict.get("started_at"):
                merged_dict["started_at"] = prev.started_at
            out[exec_id] = CheckStateRecord.model_validate(merged_dict)
        else:
            out[exec_id] = record

    return out


def merge_agent_executions(
    current: dict[str, AgentExecutionRecord] | None,
    updates: dict[str, AgentExecutionRecord | dict[str, Any]]
    | list[AgentExecutionRecord | dict[str, Any]]
    | None,
) -> dict[str, AgentExecutionRecord]:
    """Merges agent execution lifecycle records keyed by unique execution_id.
    
    Preserves complete execution history across multiple runs of the same agent.
    """
    out: dict[str, AgentExecutionRecord] = deepcopy(current) if current else {}
    if not updates:
        return out

    items: list[AgentExecutionRecord | dict[str, Any]]
    if isinstance(updates, Mapping):
        items = list(updates.values())
    elif isinstance(updates, list):
        items = updates
    else:
        raise ReducerUpdateError(f"Unsupported updates type for agent_executions: {type(updates)}")

    for item in items:
        if isinstance(item, dict):
            record = AgentExecutionRecord.model_validate(item)
        elif isinstance(item, AgentExecutionRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid agent execution item: {item}")

        exec_id = record.execution_id
        if exec_id in out:
            prev = out[exec_id]
            merged_dict = prev.model_dump()
            incoming_dict = record.model_dump(exclude_unset=True)
            merged_dict.update(incoming_dict)
            if prev.started_at and not incoming_dict.get("started_at"):
                merged_dict["started_at"] = prev.started_at
            out[exec_id] = AgentExecutionRecord.model_validate(merged_dict)
        else:
            out[exec_id] = record

    return out


def merge_evidence_provenance(
    current: dict[str, EvidenceProvenanceRecord] | None,
    updates: dict[str, EvidenceProvenanceRecord | dict[str, Any]]
    | list[EvidenceProvenanceRecord | dict[str, Any]]
    | None,
) -> dict[str, EvidenceProvenanceRecord]:
    """Merges evidence provenance records with strict collision detection and integrity validation.
    
    Raises EvidenceCollisionError if an artifact_id exists with differing SHA-256 or size_bytes.
    """
    out: dict[str, EvidenceProvenanceRecord] = deepcopy(current) if current else {}
    if not updates:
        return out

    items: list[EvidenceProvenanceRecord | dict[str, Any]]
    if isinstance(updates, Mapping):
        items = list(updates.values())
    elif isinstance(updates, list):
        items = updates
    else:
        raise ReducerUpdateError(f"Unsupported updates type for evidence_provenance: {type(updates)}")

    for item in items:
        if isinstance(item, dict):
            record = EvidenceProvenanceRecord.model_validate(item)
        elif isinstance(item, EvidenceProvenanceRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid evidence provenance item: {item}")

        art_id = record.artifact_id
        if art_id in out:
            existing = out[art_id]
            if existing.sha256.lower() != record.sha256.lower():
                raise EvidenceCollisionError(
                    f"Evidence collision for artifact '{art_id}': "
                    f"existing SHA-256 {existing.sha256} != incoming {record.sha256}"
                )
            if existing.size_bytes != record.size_bytes:
                raise EvidenceCollisionError(
                    f"Evidence collision for artifact '{art_id}': "
                    f"existing size {existing.size_bytes} != incoming {record.size_bytes}"
                )
            # Idempotent match: keep existing or merge metadata
            if record.metadata:
                merged_meta = dict(existing.metadata)
                merged_meta.update(record.metadata)
                existing_dump = existing.model_dump()
                existing_dump["metadata"] = merged_meta
                out[art_id] = EvidenceProvenanceRecord.model_validate(existing_dump)
        else:
            out[art_id] = record

    return out


def merge_findings(
    current: list[FindingRecord] | None,
    updates: list[FindingRecord | dict[str, Any]] | None,
) -> list[FindingRecord]:
    """Deduplicates findings based on deterministic fingerprint hash."""
    out: list[FindingRecord] = deepcopy(current) if current else []
    if not updates:
        return out

    seen_fingerprints: set[str] = {f.fingerprint for f in out}

    for item in updates:
        if isinstance(item, dict):
            record = FindingRecord.model_validate(item)
        elif isinstance(item, FindingRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid finding item: {item}")

        if record.fingerprint not in seen_fingerprints:
            seen_fingerprints.add(record.fingerprint)
            out.append(record)

    return out


def merge_approvals(
    current: dict[str, ApprovalRequestRecord] | None,
    updates: dict[str, ApprovalRequestRecord | dict[str, Any]]
    | list[ApprovalRequestRecord | dict[str, Any]]
    | None,
) -> dict[str, ApprovalRequestRecord]:
    """Merges approval request records keyed by unique approval_id."""
    out: dict[str, ApprovalRequestRecord] = deepcopy(current) if current else {}
    if not updates:
        return out

    items: list[ApprovalRequestRecord | dict[str, Any]]
    if isinstance(updates, Mapping):
        items = list(updates.values())
    elif isinstance(updates, list):
        items = updates
    else:
        raise ReducerUpdateError(f"Unsupported updates type for approvals: {type(updates)}")

    for item in items:
        if isinstance(item, dict):
            record = ApprovalRequestRecord.model_validate(item)
        elif isinstance(item, ApprovalRequestRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid approval item: {item}")

        appr_id = record.approval_id
        if appr_id in out:
            prev = out[appr_id]
            merged_dict = prev.model_dump()
            merged_dict.update(record.model_dump(exclude_unset=True))
            out[appr_id] = ApprovalRequestRecord.model_validate(merged_dict)
        else:
            out[appr_id] = record

    return out


def append_trace_events(
    current: list[dict[str, Any]] | None,
    updates: list[dict[str, Any]] | dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Appends trace events safely, keeping checkpoints bounded (max 1000 events)."""
    out: list[dict[str, Any]] = list(current) if current else []
    if not updates:
        return out

    if isinstance(updates, dict):
        out.append(updates)
    elif isinstance(updates, list):
        out.extend(updates)
    else:
        raise ReducerUpdateError(f"Invalid trace events update: {type(updates)}")

    return out[-1000:]


def append_unique_strings(
    current: list[str] | None,
    updates: list[str] | str | None,
) -> list[str]:
    """Appends strings without duplicate entries."""
    out: list[str] = list(current) if current else []
    if not updates:
        return out

    existing = set(out)
    to_add: list[str] = [updates] if isinstance(updates, str) else list(updates)
    for s in to_add:
        if s not in existing:
            existing.add(s)
            out.append(s)

    return out[-500:]


def append_collaboration_handoffs(
    current: list[CollaborationHandoffRecord] | None,
    updates: list[CollaborationHandoffRecord | dict[str, Any]]
    | CollaborationHandoffRecord
    | dict[str, Any]
    | None,
) -> list[CollaborationHandoffRecord]:
    """Appends cross-organization collaboration handoffs, enforcing loop bounds (max 5 hops)."""
    out: list[CollaborationHandoffRecord] = list(current) if current else []
    if not updates:
        return out

    items = [updates] if not isinstance(updates, list) else updates
    existing_ids = {h.handoff_id: idx for idx, h in enumerate(out)}

    for item in items:
        if isinstance(item, dict):
            record = CollaborationHandoffRecord.model_validate(item)
        elif isinstance(item, CollaborationHandoffRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid handoff item: {item}")

        if record.handoff_counter > 5:
            raise ReducerUpdateError(
                f"Collaboration handoff {record.handoff_id} exceeded loop limit (counter={record.handoff_counter} > 5)"
            )

        if record.handoff_id in existing_ids:
            idx = existing_ids[record.handoff_id]
            out[idx] = record
        else:
            existing_ids[record.handoff_id] = len(out)
            out.append(record)

    return out[-100:]


def append_remediation_recommendations(
    current: list[RemediationRecommendationRecord] | None,
    updates: list[RemediationRecommendationRecord | dict[str, Any]]
    | RemediationRecommendationRecord
    | dict[str, Any]
    | None,
) -> list[RemediationRecommendationRecord]:
    """Appends remediation recommendations deduplicating by recommendation_id."""
    out: list[RemediationRecommendationRecord] = list(current) if current else []
    if not updates:
        return out

    items = [updates] if not isinstance(updates, list) else updates
    existing_ids = {r.recommendation_id: idx for idx, r in enumerate(out)}

    for item in items:
        if isinstance(item, dict):
            record = RemediationRecommendationRecord.model_validate(item)
        elif isinstance(item, RemediationRecommendationRecord):
            record = item
        else:
            raise ReducerUpdateError(f"Invalid remediation item: {item}")

        if record.recommendation_id in existing_ids:
            idx = existing_ids[record.recommendation_id]
            out[idx] = record
        else:
            existing_ids[record.recommendation_id] = len(out)
            out.append(record)

    return out[-200:]

