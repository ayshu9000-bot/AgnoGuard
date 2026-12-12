import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class Organization(Base):
    """An enterprise tenant. Isolates users, products, assessments, and deployments."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("org"))
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    plan_tier: Mapped[str] = mapped_column(String(20), default="enterprise")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    """A person who signs in. Roles: admin (everything + users), tester (add products, run checks),
    viewer (read only). All signed-in users share one workspace."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("usr"))
    organization_id: Mapped[str] = mapped_column(String(32), default="org_default", index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)  # stored lower-case
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(300))
    sso_subject: Mapped[str | None] = mapped_column(String(300), nullable=True, unique=True)  # "issuer|sub"
    role: Mapped[str] = mapped_column(String(25), default="viewer")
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
    organization_id: Mapped[str] = mapped_column(String(32), default="org_default", index=True)
    project_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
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
    source_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)  # content of the analysed source
    discovery: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    target_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    target_environment: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    target_authorized_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_requested_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # members and admins only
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
    image_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)  # set once the build is healthy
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
    # Which engine runs this assessment's checks: legacy (autorun), shadow or langgraph.
    # Per-assessment opt-in; legacy stays the default and is untouched for non-opted-in rows.
    workflow_engine: Mapped[str] = mapped_column(String(10), default="legacy")
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    @validates("checks")
    def _checks_are_a_list(self, _key: str, value: Any) -> list[str]:
        """Always a list of check keys: "api,ui" is split, never iterated letter by letter."""
        if isinstance(value, str):
            return [c.strip() for c in value.split(",") if c.strip()]
        return list(value or [])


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
    # The tamper-evident chain (see audit.py). Null only on entries older than the chain.
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    key_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditHead(Base):
    """The last link of the audit chain. One row."""

    __tablename__ = "audit_head"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    seq: Mapped[int] = mapped_column(Integer)
    entry_hash: Mapped[str] = mapped_column(String(64))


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
    # queued | running | completed | error | blocked | cancelled | needs-input (waiting for the owner)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    status_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    target_url: Mapped[str] = mapped_column(String(500))
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)  # what this run tested
    artifact_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tool_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    artifacts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A run that stopped for something only the owner has (a sign-in, a code): what it asked for, how many
    # times it has asked, and whether it is being continued. No secrets. None when the run never waited.
    pause: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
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


# ─── AGENT PLATFORM MODELS ───────────────────────────────────────────────

class AgentConfig(Base):
    """Per-agent configuration override globally or scoped to a product."""

    __tablename__ = "agent_configs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("agc"))
    agent_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=True, index=True)

    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    provider_override: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model_override: Mapped[str | None] = mapped_column(String(150), nullable=True)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_tokens: Mapped[int] = mapped_column(Integer, default=2048)
    timeout_s: Mapped[float] = mapped_column(Float, default=120.0)

    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("agent_id", "product_id", name="uq_agent_product_config"),
        # SQL treats empty values as all different, so the line above allows many global rows per agent.
        # This keeps it to one: the global configuration (no product) of an agent.
        Index("uq_agent_config_global", "agent_id", unique=True, postgresql_where=text("product_id IS NULL"), sqlite_where=text("product_id IS NULL")),
    )


class AgentRun(Base):
    """One execution of an agent."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("agr"))
    agent_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=True, index=True)
    assessment_id: Mapped[str | None] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), nullable=True, index=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)

    # queued | running | completed | failed | cancelled | timed_out
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    status_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)

    input_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    output_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)

    error_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)

    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    tool_calls: Mapped[list["AgentToolCall"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    evaluation: Mapped["AgentEvalMetric | None"] = relationship(back_populates="run", uselist=False, cascade="all, delete-orphan")

    # The same key from the same person for the same agent is the same run (empty keys never collide).
    __table_args__ = (UniqueConstraint("owner_id", "agent_id", "idempotency_key", name="uq_agent_run_idempotency"),)


class AgentToolCall(Base):
    """Audit log of each individual tool execution during an agent run."""

    __tablename__ = "agent_tool_calls"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("atc"))
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)

    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # success | error | blocked | cancelled
    status: Mapped[str] = mapped_column(String(20), default="success")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)

    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["AgentRun"] = relationship(back_populates="tool_calls")


class AgentEvalMetric(Base):
    """Evaluation metrics computed upon agent run completion."""

    __tablename__ = "agent_eval_metrics"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("aem"))
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), unique=True, nullable=False)

    task_completed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    tool_selection_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    tool_success_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_tool_calls: Mapped[int] = mapped_column(Integer, default=0)

    output_schema_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)

    eval_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["AgentRun"] = relationship(back_populates="evaluation")


# ─── WORKFLOW ORCHESTRATION MODELS ─────────────────────────────────────────

class AgentWorkflowRun(Base):
    """One LangGraph orchestration of an assessment. Control plane only: the graph decides what
    happens next; the job queue and AgentRuntime do it. The checkpointer's thread_id is this id."""

    __tablename__ = "agent_workflow_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("awr"))
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    # shadow | langgraph — copied from the assessment at start; shadow never executes anything.
    mode: Mapped[str] = mapped_column(String(10), default="shadow")
    # queued | running | paused | completed | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # What a paused run waits on: approval | agent_run | test_run | None
    awaiting: Mapped[str | None] = mapped_column(String(20), nullable=True)
    awaiting_ref: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    # Last validated WorkflowState snapshot, for status views. IDs and outcomes only — no payloads.
    state_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    owner_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowApproval(Base):
    """A request for a person to approve one exact sensitive action inside a workflow run.
    Bound to action + subject + params + target + environment by params_hash; expires; single use."""

    __tablename__ = "workflow_approvals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("wap"))
    workflow_run_id: Mapped[str] = mapped_column(ForeignKey("agent_workflow_runs.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(50))  # e.g. run_check | agent_action
    subject: Mapped[dict[str, Any]] = mapped_column(JSON)  # capability, options, agent, ...
    params_hash: Mapped[str] = mapped_column(String(64), index=True)
    # pending | approved | denied | expired | consumed
    decision: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # The same request inside the same run is the same approval — never two pending rows.
    __table_args__ = (UniqueConstraint("workflow_run_id", "action", "params_hash", name="uq_workflow_approval_request"),)


class WorkflowApprovalEvent(Base):
    """Append-only audit of an approval's lifecycle. Rows are never updated or deleted."""

    __tablename__ = "workflow_approval_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("wae"))
    approval_id: Mapped[str] = mapped_column(ForeignKey("workflow_approvals.id", ondelete="CASCADE"), index=True)
    workflow_run_id: Mapped[str] = mapped_column(String(32), index=True)  # denormalized for queries
    # requested | approved | denied | expired | consumed
    event: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # who decided; null for system events
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Deployment(Base):
    """Controlled deployment record connected to assessment and release passport."""

    __tablename__ = "deployments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("dep"))
    organization_id: Mapped[str] = mapped_column(String(32), default="org_default", index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[str] = mapped_column(String(64), index=True)
    passport_id: Mapped[str] = mapped_column(String(64), index=True)
    environment: Mapped[str] = mapped_column(String(20), default="staging", index=True)  # local | staging | production
    strategy: Mapped[str] = mapped_column(String(20), default="blue-green")  # blue-green | canary | rolling
    status: Mapped[str] = mapped_column(String(20), default="planning", index=True)
    version: Mapped[str] = mapped_column(String(64))
    previous_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    container_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    plan_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    approval_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    health_checks: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    rollback_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    evidence_manifest: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    logs: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class CustomAgent(Base):
    """User-created / managed AI engineering agent specification with full governance controls."""

    __tablename__ = "custom_agents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    organization: Mapped[str] = mapped_column(String(32), default="qa", index=True)  # qa | security | devops
    role: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(32), default="testing")  # planning | testing | security | deployment | monitoring

    # Provider / Model
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    model: Mapped[str | None] = mapped_column(String(150), nullable=True)
    temperature: Mapped[float] = mapped_column(Float, default=0.2)
    max_tokens: Mapped[int] = mapped_column(Integer, default=2048)
    credential_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)  # Reference name only, never secret value

    # Work Definition & System Prompt
    purpose: Mapped[str] = mapped_column(Text, default="")
    responsibilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    tasks: Mapped[list[str]] = mapped_column(JSON, default=list)
    expected_outcomes: Mapped[list[str]] = mapped_column(JSON, default=list)
    system_prompt: Mapped[str] = mapped_column(Text, default="")

    # Tool Assignment & Permissions
    assigned_tools: Mapped[list[str]] = mapped_column(JSON, default=list)
    execution_scope: Mapped[str] = mapped_column(String(32), default="read_only")  # read_only | sandbox | restricted
    read_access: Mapped[bool] = mapped_column(Boolean, default=True)
    write_access: Mapped[bool] = mapped_column(Boolean, default=False)
    restrictions: Mapped[list[str]] = mapped_column(JSON, default=list)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)

    # Structured I/O Contracts
    input_schema_spec: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_schema_spec: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    # Execution Settings & Context Config
    timeout_s: Mapped[float] = mapped_column(Float, default=120.0)
    max_retries: Mapped[int] = mapped_column(Integer, default=1)
    token_budget: Mapped[int] = mapped_column(Integer, default=8192)
    max_concurrent_runs: Mapped[int] = mapped_column(Integer, default=2)
    context_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    workflow_assignments: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    # Lifecycle & Runtime Status
    development_status: Mapped[str] = mapped_column(String(32), default="In Development")  # Planned | In Development | Implemented | Testing | Verified
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    template_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AgentVersion(Base):
    """Immutable configuration & prompt snapshot for versioning and rollback."""

    __tablename__ = "agent_versions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("agv"))
    agent_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    change_note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version"),)


class ExecutionEvent(Base):
    """Persisted structured lifecycle event for autonomous assessments and live SSE streaming."""

    __tablename__ = "execution_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("evt"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    assessment_id: Mapped[str] = mapped_column(String(32), ForeignKey("assessments.id", ondelete="CASCADE"), index=True, nullable=False)
    workflow_run_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    organization: Mapped[str | None] = mapped_column(String(32), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="info")
    severity: Mapped[str] = mapped_column(String(16), default="info")
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    __table_args__ = (UniqueConstraint("assessment_id", "seq", name="uq_execution_event_seq"),)


class ProjectMemoryDocument(Base):
    """Persistent project-specific memory document with vector embedding for RAG & context retrieval.
    
    Isolates memories across tenant organizations and product projects.
    Stores source provenance, content hashes, and access control metadata.
    """

    __tablename__ = "project_memory_documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("mem"))
    organization_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)  # architecture | assessment_summary | approved_finding | code_structure | security_policy | guide
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    embedding_vector: Mapped[list[float] | None] = mapped_column(JSON, nullable=True)
    embedding_model: Mapped[str] = mapped_column(String(80), default="text-embedding-3-small")
    embedding_version: Mapped[str] = mapped_column(String(20), default="1.0")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        Index("ix_proj_mem_tenant_proj", "organization_id", "project_id"),
        Index("ix_proj_mem_type_hash", "project_id", "doc_type", "content_hash"),
    )


class ApiToken(Base):
    """A CI token. It can read the release gate and nothing else. Only its SHA-256 is stored."""

    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("tok"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReleaseApproval(Base):
    """One person's decision on exactly what the gate showed them (binding_hash). Never updated."""

    __tablename__ = "release_approvals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rap"))
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    approver_id: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(10))  # approve | reject
    comment: Mapped[str] = mapped_column(Text, default="")
    binding_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RiskException(Base):
    """An accepted risk for one finding, for a limited time. It never changes the check's result."""

    __tablename__ = "risk_exceptions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("rex"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    rationale: Mapped[str] = mapped_column(Text)
    compensating_control: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | rejected | revoked
    requested_by: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PentestEngagement(Base):
    """Permission to test one target intrusively, in one time window, approved by a second person."""

    __tablename__ = "pentest_engagements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("pte"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    target_url: Mapped[str] = mapped_column(String(500))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | rejected | killed
    requested_by: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProductMember(Base):
    """Who may see a restricted product (admins always may)."""

    __tablename__ = "product_members"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
