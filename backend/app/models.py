import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class User(Base):
    """A person who signs in. Roles: admin (everything + users), tester (add products, run checks),
    viewer (read only). All signed-in users share one workspace."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("usr"))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)  # stored lower-case
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(10), default="viewer")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    """A signed-in browser. Only the SHA-256 of the cookie token is stored."""

    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Product(Base):
    __tablename__ = "products"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("prd"))
    name: Mapped[str] = mapped_column(String(120))
    environment: Mapped[str] = mapped_column(String(20), default="development")
    risk_tier: Mapped[str] = mapped_column(String(10), default="tier_3")
    source_type: Mapped[str] = mapped_column(String(10))  # zip | github
    repository_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    repository_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # queued | processing | ready | failed
    status: Mapped[str] = mapped_column(String(20), default="queued")
    status_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_root: Mapped[str | None] = mapped_column(String(500), nullable=True)
    discovery: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    target_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    target_environment: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    target_authorized_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    sandbox: Mapped["Sandbox | None"] = relationship(back_populates="product", cascade="all, delete-orphan", passive_deletes=True)


class Sandbox(Base):
    """The product's app, built and running in an isolated Docker container. One per product."""

    __tablename__ = "sandboxes"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    # building | starting | running | failed | stopped
    status: Mapped[str] = mapped_column(String(20), default="building")
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recipe: Mapped[str | None] = mapped_column(String(40), nullable=True)
    image: Mapped[str | None] = mapped_column(String(120), nullable=True)
    container: Mapped[str | None] = mapped_column(String(120), nullable=True)
    url: Mapped[str | None] = mapped_column(String(200), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped["Product"] = relationship(back_populates="sandbox")


class ProductSetting(Base):
    """Per-product settings, always stored encrypted.

    scope "app":  environment variable given to the app inside its sandbox (e.g. GEMINI_API_KEY).
    scope "test": HTTP header sent with every test request (e.g. Authorization: Bearer …).
    """

    __tablename__ = "product_settings"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    scope: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # encrypted
    secret: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Explanation(Base):
    """An AI-written explanation of a failure, for the product owner. Advisory only: never used
    to decide whether anything passed."""

    __tablename__ = "explanations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("exp"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(20))  # sandbox
    fingerprint: Mapped[str] = mapped_column(String(64))  # hash of the input: same failure -> same explanation
    # pending | done | failed
    status: Mapped[str] = mapped_column(String(10), default="pending")
    content: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TestPlan(Base):
    """A testing plan the AI wrote from the owner's request in plain language. The plan is advice
    until the owner approves it; every item is validated against the same limits as a manual run."""

    __tablename__ = "test_plans"
    __test__ = False  # not a pytest test class

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pln"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    request: Mapped[str] = mapped_column(Text)
    # drafting | ready | running | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(10), default="drafting")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # [{id, capability, title, why, options, needsApproval, status, detail, runId}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # [{what, why}]: things asked for that AgnoGuard can't or won't test
    not_planned: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Assessment(Base):
    """One request to check a product: which checks to run and who gets the report."""

    __tablename__ = "assessments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("asm"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    checks: Mapped[list[str]] = mapped_column(JSON, default=list)
    owner_email: Mapped[str] = mapped_column(String(254))
    # Set by the policy engine (policy.py) when a report is built; cleared when a new run starts. Never set by AI.
    verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The workflow: the order of the checks, which are on, and conditions (see workflows.py).
    # None = the default order. Edited with PUT /assessments/{id}/workflow.
    workflow: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Report(Base):
    """A report for an assessment: the policy verdict, findings, per-check summary and evidence
    list, stored as HTML and PDF. Built again whenever the assessment's results change; every
    version is kept. The verdict comes from fixed rules (policy.py), never from AI."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rep"))
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # waiting (Finish now, a check still stopping) | queued | building | done | failed
    status: Mapped[str] = mapped_column(String(10), default="queued")
    # What the report was built from (latest runs and their end times): same input -> no new report.
    fingerprint: Mapped[str] = mapped_column(String(64))
    # Set when a person ended the assessment with "Finish now": no more automatic runs for it.
    stopped: Mapped[bool] = mapped_column(Boolean, default=False)
    verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # {reasons, failAt, checks: [...], findings: {severity: n}}
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # [{name, kind, label, bytes, sha256}] for report.html and report.pdf
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    pdf_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Job(Base):
    """A unit of background work executed by the job runner (the queue)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("job"))
    type: Mapped[str] = mapped_column(String(50))
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # queued | running | succeeded | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Setting(Base):
    """Key/value settings. Secret values are stored encrypted."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TestRun(Base):
    """One execution of one testing capability (UI, API or performance) against a product."""

    __tablename__ = "test_runs"
    __test__ = False  # not a pytest test class

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("run"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    assessment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capability: Mapped[str] = mapped_column(String(20))  # ui | api | performance
    # queued | running | completed | error | blocked | cancelled
    status: Mapped[str] = mapped_column(String(20), default="queued")
    status_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    target_url: Mapped[str] = mapped_column(String(500))
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tool_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    artifacts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TestResult(Base):
    """A normalised test result — the same shape for every testing tool."""

    __tablename__ = "test_results"
    __test__ = False

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("res"))
    run_id: Mapped[str] = mapped_column(ForeignKey("test_runs.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str] = mapped_column(String(32))
    assessment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capability: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(300))
    # passed | failed | error | blocked | unsupported | inconclusive | skipped
    status: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str | None] = mapped_column(String(10), nullable=True)
    code: Mapped[str | None] = mapped_column(String(80), nullable=True)  # e.g. Semgrep rule ids (up to 60)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual: Mapped[str | None] = mapped_column(Text, nullable=True)
    reproduction: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[list[str]] = mapped_column(JSON, default=list)
    screenshot: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tool_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
