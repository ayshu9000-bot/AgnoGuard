from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Configuration. Override with AGNOGUARD_* environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_prefix="AGNOGUARD_", extra="ignore")

    data_dir: Path = BACKEND_DIR / "data"
    allowed_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # AI model (used by UI testing and the Testing Agent). Set the key in backend/.env only.
    ai_provider: Literal["openrouter", "anthropic", "ollama"] = "openrouter"
    # Ollama Cloud (provider "ollama"). The key is only ever sent here; it must be https (http only for this PC).
    ollama_base_url: str = "https://ollama.com"
    ai_model: str = ""  # empty = the provider's default (see ai_settings.DEFAULT_MODELS)
    ai_api_key: SecretStr | None = None
    # Ask the AI model to explain a failed build automatically (sends the redacted log). Off: the owner
    # asks for an explanation with the Explain button, when needed.
    ai_explain_failures: bool = False

    # GitHub: a token allows private repos and raises the download limit (60 -> 5000 per hour).
    github_token: SecretStr | None = None

    # Product intake limits
    max_upload_mb: int = 200
    max_extracted_mb: int = 1024
    max_files: int = 50_000
    max_compression_ratio: int = 200
    github_timeout_s: float = 60.0

    # Automatic test runs (safe defaults; stronger runs are started by hand with approval)
    auto_api_seconds: int = 120
    auto_perf_users: int = 10
    auto_perf_seconds: int = 60
    auto_ui_pages: int = 15
    # AI journeys in automatic UI runs (uses the AI key; forms are never submitted automatically).
    auto_ui_journeys: bool = True
    auto_ui_journey_count: int = 3
    # Which AI agent runs UI journeys: Browser Use (the open-source browser agent, in its own locked-down
    # container; first run downloads about 2.3 GB) or AgnoGuard's own step-by-step loop.
    ui_agent: Literal["browser-use", "agnoguard"] = "browser-use"
    # Let Browser Use's model see screenshots (better on complex pages; more AI credit per step).
    browser_use_vision: bool = True
    # The port this backend listens on: Browser Use's gateway reaches the model relay here.
    api_port: int = 8000
    # Source security scan (Semgrep, Gitleaks, OSV, Trivy) in automatic runs. Needs Docker; first run downloads the scanners.
    auto_security_scan: bool = True

    # Backstop time limit for any one check (each tool has its own, shorter limits too).
    check_timeout_minutes: int = 90

    # Policy verdict: a failed result at this severity or above makes the verdict FAIL.
    policy_fail_severity: Literal["critical", "high", "medium", "low"] = "high"
    # Print each report as PDF too (in the browser container; needs Docker).
    report_pdf: bool = True

    worker_threads: int = 2
    # On shutdown, how long running jobs get to reach a safe stopping point before they are left
    # to be picked up again at the next start.
    shutdown_grace_s: float = 10.0

    # Model provider calls (per provider): most at once, most per minute (0 = no limit), retries of
    # requests that are safe to resend, and the circuit breaker (failures in a row, then a pause).
    model_max_concurrency: int = 4
    model_requests_per_minute: int = 0
    model_retries: int = 2
    circuit_failure_threshold: int = 5
    circuit_reset_s: float = 30.0

    # Observability. Nothing is sent anywhere unless these are set.
    otel_endpoint: str = ""  # OTLP/HTTP base URL, e.g. http://127.0.0.1:4318
    langfuse_host: str = ""  # e.g. http://127.0.0.1:3310 (self-hosted)
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr | None = None
    # /metrics answers only requests from this PC; with a token set, it also requires the token.
    metrics_token: SecretStr | None = None

    # Agent runs: most waiting or running at once (429 beyond it), and the longest one run may take.
    agent_max_active_runs: int = 5
    agent_run_timeout_s: int = 600

    # Workflow orchestration (LangGraph control plane). Per-assessment opt-in via
    # assessments.workflow_engine; the job queue and AgentRuntime stay the execution plane.
    workflow_max_iterations: int = 40  # hard cap on graph steps per run — the loop guard
    workflow_approval_ttl_s: int = 3600  # how long an approval request stays decidable
    workflow_resume_max_attempts: int = 3  # reconcile gives up resuming after this many lost attempts

    # Sign-in. Sessions end after this many idle hours, and always after session_max_days.
    session_idle_hours: int = 12
    session_max_days: int = 7
    # Send the session cookie over HTTPS only. Turn on when AgnoGuard is served over HTTPS.
    cookie_secure: bool = False

    # Sandbox (Docker). Untrusted product code only ever runs inside these limits.
    docker_path: str | None = None  # auto-detected when unset
    sandbox_memory: str = "1g"
    sandbox_cpus: str = "1.0"
    sandbox_pids: int = 256
    # Runtime for containers that run untrusted code: docker (default runtime), auto (gVisor where it is
    # installed and compatible) or gvisor (required; those containers don't run without it).
    sandbox_runtime: Literal["docker", "auto", "gvisor"] = "docker"
    # Scanners that need the internet reach only their allowlisted hosts, through an egress proxy.
    # Off by default until proven on the machine's Docker; turn on with AGNOGUARD_SCANNER_EGRESS_PROXY=true
    scanner_egress_proxy: bool = False
    sandbox_ttl_minutes: int = 30
    sandbox_build_timeout_s: int = 900
    sandbox_health_timeout_s: int = 120
    sandbox_db_ready_timeout_s: int = 300  # a database's first start loads the repo's .sql dumps
    # Let the running app reach the internet. Off: the app and its databases have no route out
    # (builds still download packages). Turn on only for apps that must call outside services.
    sandbox_internet: bool = False
    sandbox_autostart: bool = True  # start the sandbox when an assessment needs a running app
    auto_run_checks: bool = True  # start ready checks (safe defaults only) when the app can be reached

    # PostgreSQL, e.g. postgresql+psycopg://agnoguard:<password>@127.0.0.1:5433/agnoguard
    # (written by `python -m app.pgsetup`). Empty: SQLite in the data folder (tests use that).
    database_url: SecretStr | None = None

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url.get_secret_value().strip() if self.database_url else ""
        return url or f"sqlite:///{(self.data_dir / 'agnoguard.db').as_posix()}"

    @property
    def uses_postgres(self) -> bool:
        return self.sqlalchemy_url.startswith("postgresql")

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def sandbox_dir(self) -> Path:
        return self.data_dir / "sandbox"

    @property
    def secret_key_file(self) -> Path:
        return self.data_dir / "secret.key"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.workspaces_dir, self.uploads_dir, self.sandbox_dir):
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()
