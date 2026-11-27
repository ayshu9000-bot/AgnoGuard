from datetime import datetime
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

T = TypeVar("T")

Environment = Literal["development", "staging", "production"]
RiskTier = Literal["tier_1", "tier_2", "tier_3"]


class Camel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class ListResponse(Camel, Generic[T]):
    items: list[T]
    total: int | None = None


# ── Identity / platform ──────────────────────────────────────────────────────
class CurrentUserOut(Camel):
    id: str
    display_name: str
    email: str | None
    organization_name: str | None
    roles: list[str]


Role = Literal["admin", "tester", "viewer"]


class AuthStatusOut(Camel):
    setup_needed: bool  # no users yet: the first person creates the admin account
    user: CurrentUserOut | None


class LoginIn(Camel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class SetupIn(Camel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class PasswordIn(Camel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class UserOut(Camel):
    id: str
    name: str
    email: str
    role: Role
    active: bool
    created_at: datetime
    last_login_at: datetime | None


class UserIn(Camel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    role: Role
    password: str = Field(max_length=200)


class UserUpdateIn(Camel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)  # admin sets a new password


class ComponentStatus(Camel):
    id: str
    name: str
    health: Literal["operational", "degraded", "down", "unknown"]
    detail: str | None = None
    checked_at: datetime


# ── Products ─────────────────────────────────────────────────────────────────
class TargetOut(Camel):
    url: str
    environment: Environment
    authorized_at: datetime


class CapabilityOut(Camel):
    key: str
    label: str
    status: Literal["ready", "needs-target", "needs-spec", "unavailable", "blocked"]
    reason: str | None


CheckKey = Literal["ui", "api", "performance", "security", "deployment"]


class CheckOut(Camel):
    key: CheckKey
    label: str
    group: Literal["testing", "security", "deployment"]
    status: Literal["waiting", "ready", "running", "done", "failed", "blocked", "skipped", "cancelled"]
    reason: str | None
    run_id: str | None


class StepOut(Camel):
    key: str
    label: str
    status: Literal["pending", "active", "done", "failed", "blocked", "skipped"]
    detail: str | None


class NextOut(Camel):
    """What is happening now, or what the user should do next."""

    message: str
    tone: Literal["info", "success", "warning", "danger"]


class ReportFileOut(Camel):
    kind: Literal["html", "pdf"]
    label: str
    bytes: int
    sha256: str


class ReportOut(Camel):
    """The latest report. The verdict comes from fixed policy rules, never from AI."""

    id: str
    version: int
    status: Literal["waiting", "queued", "building", "done", "failed"]
    verdict: Literal["pass", "fail", "inconclusive"] | None
    reasons: list[str]
    files: list[ReportFileOut]
    pdf_error: str | None
    error: str | None
    created_at: datetime
    current: bool
    """False when a run started after this report was built."""


class RunIfOut(Camel):
    after: CheckKey
    result: Literal["passed", "not-passed"]


class WorkflowStepOut(Camel):
    """One step of the assessment's workflow: a check, on or off, with an optional condition."""

    capability: CheckKey
    label: str
    enabled: bool
    options: dict[str, Any]
    run_if: RunIfOut | None
    manual: bool
    """Can't start by itself: needs your approval (state-changing requests, form submits, heavy load)."""
    state: str
    reason: str | None


class AssessmentOut(Camel):
    id: str
    status: Literal["preparing", "running", "needs-action", "complete"]
    verdict: Literal["pass", "fail", "inconclusive"] | None
    owner_email: str
    created_at: datetime
    checks: list[CheckOut]
    steps: list[StepOut]
    next: NextOut
    report: ReportOut | None = None
    workflow: list[WorkflowStepOut] = []
    stopped: bool = False
    """Ended with "Finish now": nothing more starts by itself."""


class AssessmentIn(Camel):
    checks: list[CheckKey] = Field(min_length=1, max_length=5)
    owner_email: str = Field(max_length=254)

    @field_validator("owner_email")
    @classmethod
    def email(cls, v: str) -> str:
        from .assessments import normalize_email

        return normalize_email(v)


class ExplanationContentOut(Camel):
    title: str
    cause: str
    evidence: str | None
    fix: list[str]
    owner: Literal["repo", "agnoguard", "both"]


class ExplanationOut(Camel):
    """AI-written, advisory. Never used to decide a status or verdict."""

    status: Literal["pending", "done", "failed"]
    content: ExplanationContentOut | None
    error: str | None
    model: str | None


class SandboxOut(Camel):
    available: bool
    """Docker can be used on this machine."""
    needed: bool
    """False when the product has no web server to run (desktop apps, libraries)."""
    status: Literal["none", "building", "starting", "running", "failed", "stopped"]
    detail: str | None
    recipe: str | None
    url: str | None
    started_at: datetime | None
    expires_at: datetime | None
    explanation: ExplanationOut | None = None


class ProductOut(Camel):
    id: str
    name: str
    product_type: str
    environment: Environment
    risk_tier: RiskTier
    repository_url: str | None
    registered_at: datetime
    source_type: Literal["zip", "github"]
    status: Literal["queued", "processing", "ready", "failed"]
    status_detail: str | None
    discovery: dict[str, Any] | None
    target: TargetOut | None
    capabilities: list[CapabilityOut]
    assessment: AssessmentOut | None
    sandbox: SandboxOut


class GitHubProductIn(AssessmentIn):
    repository_url: str = Field(max_length=300)
    name: str | None = Field(default=None, max_length=120)
    environment: Environment = "development"
    risk_tier: RiskTier = "tier_3"


class TargetIn(Camel):
    url: str = Field(max_length=500)
    environment: Environment
    authorized: bool

    @field_validator("authorized")
    @classmethod
    def must_authorize(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Confirm you are allowed to test this target.")
        return v


# ── AI settings ──────────────────────────────────────────────────────────────
class AiSettingsOut(Camel):
    provider: Literal["openrouter", "anthropic", "ollama"] = "openrouter"
    providers: list[dict[str, str]] = [
        {"id": "openrouter", "label": "OpenRouter"},
        {"id": "anthropic", "label": "Anthropic"},
        {"id": "ollama", "label": "Ollama Cloud"},
    ]
    model: str
    configured: bool
    key_hint: str | None
    verified: bool | None
    updated_at: datetime | None


class ProductSettingOut(Camel):
    scope: Literal["app", "test"]
    name: str
    secret: bool
    value: str | None  # only for non-secret settings
    hint: str | None  # last 4 characters of a secret
    updated_at: datetime


class ProductSettingIn(Camel):
    scope: Literal["app", "test"]
    name: str = Field(min_length=1, max_length=100)
    value: str = Field(max_length=4000)
    secret: bool = True


class ProductSettingsOut(Camel):
    items: list[ProductSettingOut]
    # Environment variables the code reads (from discovery) that have no value yet.
    suggested: list[str]
    restart_needed: bool


class ConfigOut(Camel):
    max_upload_mb: int
    max_extracted_mb: int
    max_files: int
    github_token_set: bool
    sandbox_memory: str
    sandbox_cpus: str
    sandbox_ttl_minutes: int
    sandbox_build_timeout_s: int
    sandbox_autostart: bool
    auto_run_checks: bool
    auto_api_seconds: int
    auto_perf_users: int
    auto_perf_seconds: int


class AiTestOut(Camel):
    ok: bool
    message: str
