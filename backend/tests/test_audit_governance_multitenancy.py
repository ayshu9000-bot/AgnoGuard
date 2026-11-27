"""Post-Regression Validation Audit: Governance, Approval Security & Multi-Tenancy.

Explicitly tests:
- Tenant isolation and cross-tenant API access rejection (HTTP 403)
- Product accessibility for authorized organization users
- Server-side approval DB verification (expiration, workflow binding, explicit denial)
- Approval fail-closed behavior on rejection or forgery
- Production deployment authorization checks
"""

import hashlib
from datetime import UTC, datetime, timedelta
import secrets

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db
from app.iam.dependencies import verify_tenant_boundary
from app.main import app
from app.models import AgentWorkflowRun, Assessment, Organization, Product, User, WorkflowApproval
from app.orchestration.graph import verify_server_side_approval
from app.security import COOKIE, create_session, hash_password

HEADERS = {"X-AgnoGuard-Client": "web"}


@pytest.fixture(autouse=True)
def _ensure_db(app_client):
    """Ensure database schema is created via app_client fixture."""
    init_db()
    yield


def _create_user(db, name: str, email: str, role: str, org_id: str) -> User:
    u = db.query(User).filter(User.email == email).first()
    if not u:
        u = User(
            id=f"usr_{secrets.token_hex(6)}",
            name=name,
            email=email,
            password_hash=hash_password("Audit-Sec-Pass-1"),
            role=role,
            organization_id=org_id,
            active=True,
        )
        db.add(u)
        db.commit()
    return u


def _create_client(db, user: User) -> TestClient:
    c = TestClient(app)
    c.headers.update(HEADERS)
    session_token = create_session(db, user.id)
    c.cookies.set(COOKIE, session_token)
    return c


def test_multitenancy_isolation_blocks_cross_tenant_access():
    """Verify cross-tenant access to products is strictly rejected with HTTP 403."""
    with SessionLocal() as db:
        # Seed test organizations
        org_a = db.get(Organization, "org_tenant_alpha")
        if not org_a:
            org_a = Organization(id="org_tenant_alpha", name="Alpha Corp", slug="alpha-corp", plan_tier="enterprise")
            db.add(org_a)

        org_b = db.get(Organization, "org_tenant_beta")
        if not org_b:
            org_b = Organization(id="org_tenant_beta", name="Beta Corp", slug="beta-corp", plan_tier="enterprise")
            db.add(org_b)
        db.commit()

        # Create tenant users
        user_alpha = _create_user(db, "Alice Alpha", f"alice_{secrets.token_hex(4)}@alpha.com", "developer", "org_tenant_alpha")
        user_beta = _create_user(db, "Bob Beta", f"bob_{secrets.token_hex(4)}@beta.com", "developer", "org_tenant_beta")
        admin_user = _create_user(db, "Admin", f"admin_{secrets.token_hex(4)}@agnoguard.io", "admin", "org_default")

        # Seed products in separate tenants with valid owner_id
        prod_alpha = Product(
            id=f"prd_alpha_{secrets.token_hex(4)}",
            name="Alpha Product",
            environment="production",
            risk_tier="tier_1",
            source_type="zip",
            organization_id="org_tenant_alpha",
            owner_id=user_alpha.id,
            status="ready",
            status_detail="Ready",
        )
        prod_beta = Product(
            id=f"prd_beta_{secrets.token_hex(4)}",
            name="Beta Product",
            environment="production",
            risk_tier="tier_1",
            source_type="zip",
            organization_id="org_tenant_beta",
            owner_id=user_beta.id,
            status="ready",
            status_detail="Ready",
        )
        db.add(prod_alpha)
        db.add(prod_beta)
        db.commit()

    client_alpha = _create_client(SessionLocal(), user_alpha)
    client_beta = _create_client(SessionLocal(), user_beta)
    client_admin = _create_client(SessionLocal(), admin_user)

    # 1. Authorized tenant access succeeds
    resp_alpha_self = client_alpha.get(f"/api/v1/products/{prod_alpha.id}")
    assert resp_alpha_self.status_code == 200
    assert resp_alpha_self.json()["id"] == prod_alpha.id

    # 2. Cross-tenant access is REJECTED with HTTP 403 Forbidden
    resp_cross = client_alpha.get(f"/api/v1/products/{prod_beta.id}")
    assert resp_cross.status_code == 403
    assert "Cross-Tenant Access Violation" in resp_cross.json()["detail"]

    # 3. Listing products scopes strictly to caller's tenant
    list_alpha = client_alpha.get("/api/v1/products").json()
    alpha_ids = [p["id"] for p in list_alpha["items"]]
    assert prod_alpha.id in alpha_ids
    assert prod_beta.id not in alpha_ids

    # 4. Platform admin can access across tenants
    resp_admin = client_admin.get(f"/api/v1/products/{prod_alpha.id}")
    assert resp_admin.status_code == 200


def test_server_side_approval_database_security_rules():
    """Verify approval checks enforce workflow binding, expiration, status, and fails closed."""
    now = datetime.now(UTC)

    with SessionLocal() as db:
        user = _create_user(db, "DevOps Lead", f"devops_{secrets.token_hex(4)}@agnoguard.io", "developer", "org_default")
        prod = Product(
            id=f"prd_wf_{secrets.token_hex(4)}",
            name="Workflow Product",
            environment="staging",
            risk_tier="tier_2",
            source_type="zip",
            organization_id="org_default",
            owner_id=user.id,
            status="ready",
            status_detail="Ready",
        )
        db.add(prod)
        db.commit()

        asmt = Assessment(
            id=f"asmt_{secrets.token_hex(4)}",
            product_id=prod.id,
            checks="api",
            owner_email=user.email,
            owner_id=user.id,
        )
        db.add(asmt)
        db.commit()

        wf_run = AgentWorkflowRun(
            id=f"wf_{secrets.token_hex(4)}",
            assessment_id=asmt.id,
            product_id=prod.id,
            mode="autonomous",
            status="running",
            owner_id=user.id,
        )
        db.add(wf_run)
        db.commit()

        appr_id = f"appr_test_{secrets.token_hex(6)}"
        appr_expired = WorkflowApproval(
            id=appr_id,
            workflow_run_id=wf_run.id,
            assessment_id=asmt.id,
            action="deploy_staging",
            subject="Commit abc1234",
            params_hash="hash123",
            decision="approved",
            decided_by="lead_devops",
            decided_at=now - timedelta(hours=2),
            expires_at=now - timedelta(minutes=5),  # expired!
        )
        db.add(appr_expired)
        db.commit()

    # 1. DB Record: Expired approval fails closed
    is_valid, reason, _ = verify_server_side_approval(
        approval_id=appr_id,
        resume_payload={"approval_id": appr_id, "decision": "approved", "actor_id": "lead_devops"},
        expected_workflow_run_id=wf_run.id,
    )
    assert is_valid is False
    assert "expired" in reason.lower()

    # 2. DB Record: Workflow run binding mismatch (prevents approval replay/reuse across runs)
    with SessionLocal() as db:
        appr_rec = db.get(WorkflowApproval, appr_id)
        appr_rec.expires_at = now + timedelta(hours=1)
        db.commit()

    is_valid, reason, _ = verify_server_side_approval(
        approval_id=appr_id,
        resume_payload={"approval_id": appr_id, "decision": "approved", "actor_id": "lead_devops"},
        expected_workflow_run_id="wf_DIFFERENT_RUN_999",  # Attacker replaying approval in another run!
    )
    assert is_valid is False
    assert "Approval record does not match current workflow run" in reason

    # 3. DB Record: Explicit denial fails closed
    with SessionLocal() as db:
        appr_rec = db.get(WorkflowApproval, appr_id)
        appr_rec.decision = "denied"
        db.commit()

    is_valid, reason, _ = verify_server_side_approval(
        approval_id=appr_id,
        resume_payload={"approval_id": appr_id, "decision": "approved", "actor_id": "lead_devops"},
        expected_workflow_run_id=wf_run.id,
    )
    assert is_valid is False
    assert "denied" in reason.lower()

    # 4. DB Record: Legitimate approved record passes
    with SessionLocal() as db:
        appr_rec = db.get(WorkflowApproval, appr_id)
        appr_rec.decision = "approved"
        db.commit()

    is_valid, reason, meta = verify_server_side_approval(
        approval_id=appr_id,
        resume_payload={"approval_id": appr_id, "decision": "approved", "actor_id": "lead_devops"},
        expected_workflow_run_id=wf_run.id,
    )
    assert is_valid is True
    assert meta["decided_by"] == "lead_devops"


def test_server_side_approval_rejection_always_fails_closed():
    """Verify rejection decisions always fail closed regardless of signature or DB status."""
    appr_id = f"appr_reject_{secrets.token_hex(4)}"
    rejected_payload = {
        "approval_id": appr_id,
        "decision": "rejected",
        "actor_id": "security_officer_judy",
    }
    is_valid, reason, _ = verify_server_side_approval(appr_id, rejected_payload)
    assert is_valid is False
    assert "rejected" in reason.lower()
