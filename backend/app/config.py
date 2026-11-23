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
    ai_provider: Literal["openrouter", "anthropic"] = "openrouter"
    ai_model: str = ""  # empty = the provider's default (see ai_settings.DEFAULT_MODELS)
    ai_api_key: SecretStr | None = None
    # When the app can't be built or started, ask the AI model to explain why (sends the redacted log).
    ai_explain_failures: bool = True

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
    # Source security scan (Semgrep, Gitleaks, OSV, Trivy) in automatic runs. Needs Docker; first run downloads the scanners.
    auto_security_scan: bool = True

    # Backstop time limit for any one check (each tool has its own, shorter limits too).
    check_timeout_minutes: int = 90

    # Policy verdict: a failed result at this severity or above makes the verdict FAIL.
    policy_fail_severity: Literal["critical", "high", "medium", "low"] = "high"
    # Print each report as PDF too (in the browser container; needs Docker).
    report_pdf: bool = True

    worker_threads: int = 2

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
