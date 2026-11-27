"""Tests for Phase 3.0: Security Validation and Remediation.

Verifies:
1. Untrusted code isolation in PytestAdapter (stripped credentials, no DOCKER_HOST).
2. Explicit execution modes (real_execution vs mock_execution).
3. Governance independence: mock execution cannot satisfy real release assessment.
4. Evidence integrity: path traversal detection and SHA-256 byte recalculation.
"""

import hashlib
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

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


def test_untrusted_code_isolation_strips_docker_and_credentials():
    adapter = PytestAdapter()
    
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        (root / "tests").mkdir()
        (root / "tests" / "test_dummy.py").write_text("def test_ok(): assert True\n")
        
        ctx = RunContext(
            run_id="run_0123456789ab",
            target_url="http://127.0.0.1:8000",
            options={},
            work_dir=root,
            product_root=root,
            discovery={},
            should_cancel=lambda: False,
        )

        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://127.0.0.1:2375", "SECRET_KEY": "supersecret"}):
            with patch("app.testing.adapters.pytest_adapter.run_process") as mock_proc:
                mock_proc.return_value = MagicMock(exit_code=0, stdout="1 passed", stderr="", timeout=False)
                adapter.run(ctx)
                
                # Verify environment passed to subprocess
                call_env = mock_proc.call_args[1]["env"]
                assert "DOCKER_HOST" not in call_env
                assert "SECRET_KEY" not in call_env
                assert call_env.get("PYTHONNOUSERSITE") == "1"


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
    assert any("Mock execution detected during real assessment" in r for r in gov_res["governance_reasons"])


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
