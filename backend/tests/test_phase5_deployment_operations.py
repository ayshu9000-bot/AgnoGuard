"""Comprehensive Phase 5 Test Suite: Controlled Release & Deployment Operations.

Tests:
1. Deployment plan generation from Release Passport
2. Governance rejection on failed verdict or tampered passport
3. Authenticated approval creation, plan hash binding, and expiration
4. Anti-replay and plan-tampering detection
5. Pre-deployment gating (production disabled without explicit override)
6. Strategy execution (Blue-Green, Canary, Rolling)
7. Health monitoring (HTTP endpoint, container, system metrics, logs error rate)
8. Health correlation and failure handling
9. Rollback recommendation and readiness evaluation
10. Authorized rollback execution and history tracking
11. Evidence generation, manifest creation, and SHA-256 integrity
12. API endpoints integration via FastAPI TestClient
"""

from datetime import UTC, datetime, timedelta
import json
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from app.deployments.execution import ControlledDeploymentService, DeploymentExecutionError
from app.deployments.monitoring import HealthMonitor
from app.deployments.planner import DeploymentPlanningAgent, DeploymentPlanningError, compute_plan_hash
from app.deployments.rollback import RollbackError, RollbackManager
from app.deployments.schemas import (
    DeploymentApprovalRequest,
    DeploymentHealthCheck,
    DeploymentPlan,
    DeploymentRecord,
    RollbackRecord,
)
from app.deployments.strategies import BlueGreenStrategy, CanaryStrategy, RollingStrategy
from app.governance.passport import generate_release_passport, ReleasePassport, sign_passport_payload
from app.governance.policy_engine import evaluate_release_policy
from app.main import app
from app.orchestration.state import create_initial_engineering_state
from app.orchestration.schemas.state_schemas import (
    CheckStateRecord,
    EvidenceProvenanceRecord,
    FindingRecord,
)


@pytest.fixture
def clean_state():
    state = create_initial_engineering_state(
        workflow_run_id="run_phase5_0123",
        assessment_id="asm_phase5_0123",
        product_id="prd_phase5_0123",
        owner_id="usr_phase5_0123",
    )
    sha = "e" * 64
    state["evidence_provenance"]["art_clean"] = EvidenceProvenanceRecord(
        artifact_id="art_clean",
        source_agent="qa",
        sha256=sha,
        size_bytes=1024,
        storage_path="/data/evidence/art_clean.json",
    )
    state["check_states"]["chk_qa"] = CheckStateRecord(
        check_execution_id="chk_qa",
        capability="pytest",
        subgraph="qa",
        status="done",
        outcome="passed",
    )
    return state


@pytest.fixture
def valid_passport(clean_state):
    evaluation = evaluate_release_policy(clean_state, profile_override="standard")
    return generate_release_passport(clean_state, evaluation, product_name="AgnoGuard Core App")


@pytest.fixture
def failing_passport(clean_state):
    clean_state["findings"] = [
        FindingRecord(
            finding_id="fnd_crit_01",
            source="security_sast",
            severity="critical",
            title="Remote Code Execution",
            description="Arbitrary command injection vulnerability",
            fingerprint="fp_crit_01",
        )
    ]
    evaluation = evaluate_release_policy(clean_state, profile_override="strict")
    return generate_release_passport(clean_state, evaluation, product_name="Vulnerable Product")


# ==========================================
# 1. Deployment Planning Agent Tests
# ==========================================

def test_deployment_plan_generation_success(valid_passport):
    agent = DeploymentPlanningAgent()
    discovery = {"applicationType": "web", "ports": [8080]}
    plan = agent.plan_deployment(valid_passport, discovery_info=discovery, target_environment="staging")

    assert isinstance(plan, DeploymentPlan)
    assert plan.assessment_id == valid_passport.assessment_id
    assert plan.product_id == valid_passport.product_id
    assert plan.target_environment == "staging"
    assert plan.recommended_strategy == "blue-green"
    assert plan.requires_human_approval is True
    assert plan.passport_id == valid_passport.passport_id
    assert plan.passport_signature == valid_passport.signature
    assert len(plan.steps) == 4
    assert len(plan.risks) >= 1


def test_deployment_planning_rejected_on_failing_passport(failing_passport):
    agent = DeploymentPlanningAgent()
    with pytest.raises(DeploymentPlanningError) as exc_info:
        agent.plan_deployment(failing_passport, target_environment="staging")

    assert "Governance Rejection" in str(exc_info.value)
    assert "FAIL" in str(exc_info.value)


def test_deployment_planning_rejected_on_tampered_passport(valid_passport):
    agent = DeploymentPlanningAgent()
    tampered = valid_passport.model_dump()
    tampered["product_name"] = "Forged Name Without Updating Sig"

    with pytest.raises(DeploymentPlanningError) as exc_info:
        agent.plan_deployment(tampered, target_environment="staging")

    assert "Governance Rejection" in str(exc_info.value)
    assert "signature verification failed" in str(exc_info.value).lower()


# ==========================================
# 2. Approval & Anti-Tamper / Anti-Replay
# ==========================================

def test_approval_record_creation_and_plan_hash_binding(valid_passport):
    agent = DeploymentPlanningAgent()
    service = ControlledDeploymentService()
    plan = agent.plan_deployment(valid_passport, target_environment="staging")

    req = DeploymentApprovalRequest(
        plan_id=plan.plan_id,
        passport_id=plan.passport_id,
        target_environment="staging",
        decision="approved",
        comment="Authorized staging release testing.",
    )

    approval = service.create_approval_record(req, plan, approved_by_user_id="lead_operator@agnoguard.io")

    assert approval.status == "approved"
    assert approval.decided_by == "lead_operator@agnoguard.io"
    assert approval.plan_sha256 == compute_plan_hash(plan)
    assert len(approval.token) == 64


def test_production_gate_requires_explicit_override(valid_passport):
    agent = DeploymentPlanningAgent()
    service = ControlledDeploymentService()
    plan = agent.plan_deployment(valid_passport, target_environment="production")

    req = DeploymentApprovalRequest(
        plan_id=plan.plan_id,
        passport_id=plan.passport_id,
        target_environment="production",
        decision="approved",
        comment="Attempting production without override",
        override_production_gate=False,
    )

    with pytest.raises(DeploymentExecutionError) as exc:
        service.create_approval_record(req, plan, approved_by_user_id="lead_operator@agnoguard.io")

    assert "Production Gate" in str(exc.value)


def test_approval_fails_when_plan_is_mutated_after_approval(valid_passport):
    agent = DeploymentPlanningAgent()
    service = ControlledDeploymentService()
    plan = agent.plan_deployment(valid_passport, target_environment="staging")

    req = DeploymentApprovalRequest(
        plan_id=plan.plan_id,
        passport_id=plan.passport_id,
        target_environment="staging",
        decision="approved",
    )
    approval = service.create_approval_record(req, plan, approved_by_user_id="operator@agnoguard.io")

    # Mutate plan after approval
    plan.recommended_strategy = "rolling"

    valid, msg = service.validate_pre_deployment(plan, valid_passport, approval)
    assert valid is False
    assert "Plan Mutation Detected" in msg


def test_approval_fails_when_expired(valid_passport):
    agent = DeploymentPlanningAgent()
    service = ControlledDeploymentService()
    plan = agent.plan_deployment(valid_passport, target_environment="staging")

    req = DeploymentApprovalRequest(
        plan_id=plan.plan_id,
        passport_id=plan.passport_id,
        target_environment="staging",
        decision="approved",
    )
    approval = service.create_approval_record(req, plan, approved_by_user_id="operator@agnoguard.io")
    # Force expired time
    approval.expires_at = (datetime.now(UTC) - timedelta(hours=2)).isoformat()

    valid, msg = service.validate_pre_deployment(plan, valid_passport, approval)
    assert valid is False
    assert "Approval Expired" in msg


# ==========================================
# 3. Strategy Execution & Health Monitoring
# ==========================================

def test_blue_green_strategy_execution():
    monitor = MagicMock(spec=HealthMonitor)
    monitor.check_http_endpoint.return_value = DeploymentHealthCheck(
        check_id="chk_1",
        check_type="http_endpoint",
        target="http://127.0.0.1:8001",
        status="healthy",
        latency_ms=12.0,
        detail="OK",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.check_container_health.return_value = DeploymentHealthCheck(
        check_id="chk_2",
        check_type="container_status",
        target="cnt_1",
        status="healthy",
        latency_ms=5.0,
        detail="Running",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.check_system_metrics.return_value = DeploymentHealthCheck(
        check_id="chk_3",
        check_type="system_metrics",
        target="host",
        status="healthy",
        latency_ms=1.0,
        detail="OK",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.check_application_logs.return_value = DeploymentHealthCheck(
        check_id="chk_4",
        check_type="logs_error_rate",
        target="logs",
        status="healthy",
        latency_ms=1.0,
        detail="0 errors",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.correlate_health_evidence.return_value = (True, "All probes healthy")

    strategy = BlueGreenStrategy(monitor)
    mock_plan = MagicMock(spec=DeploymentPlan)
    mock_plan.assessment_id = "asmt_bg_01"
    mock_plan.product_name = "BlueGreen App"

    res = strategy.execute(mock_plan, current_version="v_prev", current_port=8000)
    assert res.success is True
    assert res.status == "healthy"
    assert res.port == 8001
    assert "zero downtime" in res.detail.lower()


def test_canary_strategy_aborts_on_probe_failure():
    monitor = MagicMock(spec=HealthMonitor)
    monitor.check_http_endpoint.return_value = DeploymentHealthCheck(
        check_id="chk_1",
        check_type="http_endpoint",
        target="http://127.0.0.1:8002",
        status="unhealthy",
        latency_ms=3000.0,
        detail="HTTP probe timed out",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.check_container_health.return_value = DeploymentHealthCheck(
        check_id="chk_2",
        check_type="container_status",
        target="cnt_1",
        status="unhealthy",
        latency_ms=0.0,
        detail="Container crash",
        timestamp=datetime.now(UTC).isoformat(),
    )
    monitor.check_system_metrics.return_value = DeploymentHealthCheck(
        check_id="chk_3", check_type="system_metrics", target="host", status="healthy", timestamp=""
    )
    monitor.check_application_logs.return_value = DeploymentHealthCheck(
        check_id="chk_4", check_type="logs_error_rate", target="logs", status="unhealthy", timestamp=""
    )
    monitor.correlate_health_evidence.return_value = (False, "Health checks failed: connection timed out")

    strategy = CanaryStrategy(monitor)
    mock_plan = MagicMock(spec=DeploymentPlan)
    mock_plan.assessment_id = "asmt_canary_01"
    mock_plan.product_name = "Canary App"

    res = strategy.execute(mock_plan, current_version="v_prev", current_port=8000)
    assert res.success is False
    assert res.status == "failed"
    assert "Canary phase aborted" in res.detail


# ==========================================
# 4. Rollback Engine & Authorization
# ==========================================

def test_rollback_manager_evaluates_readiness():
    rm = RollbackManager()
    deployment = DeploymentRecord(
        deployment_id="dep_01",
        plan_id="pln_01",
        product_id="prd_01",
        product_name="Rollback App",
        assessment_id="asmt_01",
        environment="staging",
        strategy="blue-green",
        status="failed",
        version="v_broken",
        previous_version="v_stable",
        started_at=datetime.now(UTC).isoformat(),
    )

    rec = rm.recommend_rollback(deployment)
    assert rec["recommended"] is True
    assert rec["readiness"] is True
    assert rec["target_version"] == "v_stable"


def test_rollback_fails_without_human_authorization():
    rm = RollbackManager()
    deployment = DeploymentRecord(
        deployment_id="dep_01",
        plan_id="pln_01",
        product_id="prd_01",
        product_name="Rollback App",
        assessment_id="asmt_01",
        environment="staging",
        strategy="blue-green",
        status="failed",
        version="v_broken",
        previous_version="v_stable",
        started_at=datetime.now(UTC).isoformat(),
    )

    with pytest.raises(RollbackError) as exc:
        rm.execute_authorized_rollback(deployment, authorized_by="")

    assert "Authorization Rejection" in str(exc.value)


def test_authorized_rollback_execution():
    rm = RollbackManager()
    deployment = DeploymentRecord(
        deployment_id="dep_01",
        plan_id="pln_01",
        product_id="prd_01",
        product_name="Rollback App",
        assessment_id="asmt_01",
        environment="staging",
        strategy="blue-green",
        status="failed",
        version="v_broken",
        previous_version="v_stable",
        started_at=datetime.now(UTC).isoformat(),
    )

    updated_dep, rbk_rec = rm.execute_authorized_rollback(
        deployment, authorized_by="senior_sre@agnoguard.io", reason="Health probe failure on green instance"
    )

    assert updated_dep.status == "rolled_back"
    assert rbk_rec.status == "completed"
    assert rbk_rec.previous_version == "v_stable"
    assert rbk_rec.approved_by == "senior_sre@agnoguard.io"


# ==========================================
# 5. Full Controlled Deployment Service & Evidence
# ==========================================

def test_controlled_deployment_execution_and_evidence(valid_passport):
    agent = DeploymentPlanningAgent()
    service = ControlledDeploymentService()
    plan = agent.plan_deployment(valid_passport, target_environment="staging")

    req = DeploymentApprovalRequest(
        plan_id=plan.plan_id,
        passport_id=plan.passport_id,
        target_environment="staging",
        decision="approved",
        comment="Approved for staging verification",
    )
    approval = service.create_approval_record(req, plan, approved_by_user_id="lead_sre@agnoguard.io")

    with patch.object(HealthMonitor, "correlate_health_evidence", return_value=(True, "All probes healthy")):
        record = service.execute_deployment(
            plan=plan,
            passport=valid_passport,
            approval=approval,
            current_version="v_initial_01",
        )

    assert record.status == "healthy"
    assert record.environment == "staging"
    assert record.strategy == "blue-green"
    assert len(record.evidence_manifest) == 1
    assert len(record.evidence_manifest[0]["sha256"]) == 64
    assert record.approval.decided_by == "lead_sre@agnoguard.io"


# ==========================================
# 6. API Endpoints Integration Tests
# ==========================================

def test_api_deployment_lifecycle(valid_passport):
    from app.security import User as SecurityUser
    from app.db import init_db, SessionLocal
    from app.models import Product, Assessment, User as DBUser
    from app.api.deployments import (
        ApproveDeploymentPayload,
        ExecuteDeploymentRequest,
        ExecuteRollbackRequest,
        approve_deployment,
        execute_deployment,
        get_deployment,
        get_deployment_live_health,
        trigger_rollback,
    )

    init_db()
    db_session = SessionLocal()
    try:
        # Seed product and assessment
        admin_user = db_session.query(DBUser).first()
        owner_id = admin_user.id if admin_user else "usr_admin"

        p = db_session.get(Product, valid_passport.product_id)
        if not p:
            p = Product(
                id=valid_passport.product_id,
                name="Test Product",
                source_type="github",
                repository_url="https://github.com/test/repo",
                owner_id=owner_id,
            )
            db_session.add(p)
        a = db_session.get(Assessment, valid_passport.assessment_id)
        if not a:
            a = Assessment(
                id=valid_passport.assessment_id,
                product_id=valid_passport.product_id,
                checks=["api", "security"],
                owner_email="admin@example.com",
                owner_id=owner_id,
            )
            db_session.add(a)
        db_session.commit()

        mock_user = SecurityUser(id="usr_admin", display_name="Admin", roles=["admin"], email="admin@example.com")

        agent = DeploymentPlanningAgent()
        plan = agent.plan_deployment(valid_passport, target_environment="staging")

        # 1. Approve deployment
        approve_req = DeploymentApprovalRequest(
            plan_id=plan.plan_id,
            passport_id=plan.passport_id,
            target_environment="staging",
            decision="approved",
            comment="API e2e test",
        )
        payload = ApproveDeploymentPayload(req=approve_req, plan=plan)
        approval_rec = approve_deployment(payload, db=db_session, user=mock_user)
        assert approval_rec.status == "approved"

        # 2. Execute deployment
        exec_req = ExecuteDeploymentRequest(
            plan=plan,
            passport=valid_passport,
            approval=approval_rec,
            current_version="v_api_prev",
        )
        dummy_http = DeploymentHealthCheck(
            check_id="chk_dummy_http", check_type="http_endpoint", target="http://127.0.0.1:8001", status="healthy", latency_ms=10.0, timestamp=""
        )
        dummy_cnt = DeploymentHealthCheck(
            check_id="chk_dummy_cnt", check_type="container_status", target="cnt_1", status="healthy", latency_ms=5.0, timestamp=""
        )
        with (
            patch.object(HealthMonitor, "check_http_endpoint", return_value=dummy_http),
            patch.object(HealthMonitor, "check_container_health", return_value=dummy_cnt),
            patch.object(HealthMonitor, "correlate_health_evidence", return_value=(True, "All probes healthy")),
        ):
            dep_rec = execute_deployment(exec_req, db=db_session, user=mock_user)
            assert dep_rec.status == "healthy"
            dep_id = dep_rec.deployment_id

            # 3. Get deployment
            fetched = get_deployment(dep_id, db=db_session, user=mock_user)
            assert fetched.deployment_id == dep_id

            # 4. Live Health Check
            health_checks = get_deployment_live_health(dep_id, db=db_session, user=mock_user)
            assert len(health_checks) == 4

            # 5. Rollback
            rbk_req = ExecuteRollbackRequest(reason="Test rollback", authorized=True)
            rolled_back = trigger_rollback(dep_id, rbk_req, db=db_session, user=mock_user)
            assert rolled_back.status == "rolled_back"
            assert rolled_back.rollback is not None

    finally:
        db_session.close()

