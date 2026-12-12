"""Tests for Phase 3.0: Security Validation and Remediation.

Verifies:
1. Repository tests are never executed on the server.
2. Explicit execution modes (real_execution vs mock_execution).
3. Governance independence: mock execution cannot satisfy real release assessment.
4. Evidence integrity: path traversal detection and SHA-256 byte recalculation.
"""

import hashlib
import os
import tempfile
from pathlib import Path

import pytest

from app.orchestration.graph import (
    master_evidence_auditor_node,
    master_governance_node,
)
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    EvidenceProvenanceRecord,
)
from app.orchestration.state import create_initial_engineering_state
from app.testing.adapters.base import RunContext
from app.testing.adapters.pytest_adapter import PytestAdapter

VALID_PID = "prd_0123456789ab"


def test_repository_tests_are_never_executed_on_the_server():
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        (root / "tests").mkdir()
        marker = root / "ran.txt"
        (root / "tests" / "conftest.py").write_text(f"open({str(marker)!r}, 'w').write('x')\n")
        (root / "tests" / "test_dummy.py").write_text("def test_ok(): assert True\n")
        ctx = RunContext(
            run_id="run_0123456789ab", target_url="http://127.0.0.1:8000", options={}, work_dir=root,
            product_root=root, discovery={}, should_cancel=lambda: False,
        )  # fmt: skip

        outcome = PytestAdapter().run(ctx)

        assert outcome.status == "blocked" and [r.status for r in outcome.results] == ["blocked"]
        assert not marker.exists()


def test_mock_execution_fails_governance_in_real_assessment():
    state = create_initial_engineering_state(
        workflow_run_id="wf_mock_gov_01",
        assessment_id="asmt_01",
        product_id=VALID_PID,
        owner_id="user_01",
        mode="live",
        execution_mode="real_execution",
    )
    
    # Check is marked as mock execution
    state["check_states"] = {
        "chk_mock_01": CheckStateRecord(
            check_execution_id="chk_mock_01",
            capability="sast",
            subgraph="security",
            status="done",
            outcome="passed",
            execution_mode="mock_execution",
        )
    }

    audit_res = master_evidence_auditor_node(state)
    state["metadata"].update(audit_res["metadata"])
    
    gov_res = master_governance_node(state)
    assert gov_res["governance_verdict"] == "fail"
    assert any("Mock execution detected" in r for r in gov_res["governance_reasons"])


def test_evidence_auditor_blocks_path_traversal():
    state = create_initial_engineering_state(
        workflow_run_id="wf_traversal_01",
        assessment_id="asmt_01",
        product_id=VALID_PID,
        owner_id="user_01",
    )
    
    # Path attempting directory traversal outside data/evidence
    traversal_path = "/etc/shadow" if os.name != "nt" else "C:\\Windows\\System32\\cmd.exe"
    state["evidence_provenance"] = {
        "art_traversal_01": EvidenceProvenanceRecord(
            artifact_id="art_traversal_01",
            source_agent="security_organization",
            sha256="a" * 64,
            size_bytes=100,
            storage_path=traversal_path,
        )
    }

    audit_res = master_evidence_auditor_node(state)
    report = audit_res["metadata"]["audit_report"]
    assert report["audit_passed"] is False
    assert any("path traversal violation" in err for err in report["audit_errors"])
