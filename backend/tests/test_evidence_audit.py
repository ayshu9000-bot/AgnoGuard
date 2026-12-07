from app.config import settings
from app.orchestration.graph import master_evidence_auditor_node
from app.orchestration.schemas.state_schemas import EvidenceProvenanceRecord
from app.orchestration.state import create_initial_engineering_state


def _state():
    return create_initial_engineering_state(
        workflow_run_id="wf_test",
        assessment_id="asm_test",
        product_id="prd_test",
        owner_id="usr_test",
    )


def test_empty_evidence_cannot_pass_audit(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)

    result = master_evidence_auditor_node(_state())

    assert result["metadata"]["audit_report"]["audit_passed"] is False
    assert "No evidence artifacts were collected" in result["metadata"]["audit_report"]["audit_errors"]


def test_missing_artifact_file_fails_audit(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    state = _state()
    state["evidence_provenance"] = {
        "art_missing": EvidenceProvenanceRecord(
            artifact_id="art_missing",
            source_agent="qa",
            sha256="a" * 64,
            size_bytes=17,
            storage_path=str(tmp_path / "evidence" / "missing.json"),
        )
    }

    result = master_evidence_auditor_node(state)

    assert result["metadata"]["audit_report"]["audit_passed"] is False
    assert "Artifact 'art_missing' is missing from evidence storage" in result["metadata"]["audit_report"]["audit_errors"]
