"""Agent Runtime Engine: runs one agent run and keeps its record true.

Every change of a run's state is one conditional UPDATE ("only if it is still in state X"), so
two things can never both win: a cancel and a late completion, a finish and a timeout, or two
workers picking up the same run. A run that was cancelled stays cancelled.

States: queued -> running -> completed | failed | cancelled | timed_out. Nothing leaves a final state.
An agent can only report `completed` or `failed`; it never sets the run's state or a verdict of its own.
"""

import logging
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select, update

from app import workspace
from app.config import settings
from app.db import SessionLocal
from app.models import AgentEvalMetric, AgentRun, Product, ProductSetting, TestResult, TestRun, utcnow
from app.security import decrypt
from .config import effective, resolve_model
from .context import AgentCancelledException, ExecutionContext, SecretRedactor, SecurityViolationError
from .interface import AgentInput, AgentOutput
from .models.exceptions import ModelProviderError
from .models.factory import ModelProviderFactory
from .registry import AgentRegistry
from .tools.builtins.filesystem_tool import FilesystemTool
from .tools.executor import ToolExecutor
from .tools.registry import ToolRegistry

# Register default built-in tools
ToolRegistry.register(FilesystemTool())

log = logging.getLogger(__name__)

FINAL = ("completed", "failed", "cancelled", "timed_out")
ACTIVE = ("queued", "running")
AGENT_MAY_REPORT = ("completed", "failed")  # anything else an agent returns counts as a failure

MODEL_ERROR_CODES = {
    "AuthenticationError": "MODEL_AUTH",
    "RateLimitError": "MODEL_RATE_LIMIT",
    "InsufficientCreditError": "MODEL_CREDIT",
    "ContextLengthExceededError": "MODEL_CONTEXT_LENGTH",
    "ModelNotFoundError": "MODEL_NOT_FOUND",
    "ProviderConnectionError": "MODEL_CONNECTION",
    "InvalidResponseError": "MODEL_RESPONSE",
}

# agent_id -> hook(run_id), called once a run reaches a final state. planner.py uses it to turn a
# completed Testing Agent run into a real plan. A hook must never raise into the runtime.
_FINISHED_HOOKS: dict[str, Callable[[str], None]] = {}


def register_finished_hook(agent_id: str, hook: Callable[[str], None]) -> None:
    _FINISHED_HOOKS[agent_id] = hook


def scrub_text(text: str) -> str:
    """Generic secret patterns out of a message (used where no run context exists yet)."""
    from app.testing.redact import redact  # noqa: PLC0415

    return redact(text, limit=4000) or ""


def transition(run_id: str, allowed_from: tuple[str, ...], status: str, **fields: Any) -> bool:
    """Move a run to `status` only if it is still in one of `allowed_from`. True if this call did it."""
    if status in FINAL:
        fields.setdefault("finished_at", utcnow())
    with SessionLocal() as db:
        done = db.execute(update(AgentRun).where(AgentRun.id == run_id, AgentRun.status.in_(allowed_from)).values(status=status, **fields))
        db.commit()
        return done.rowcount == 1


def scrub_json(value: Any, redactor: SecretRedactor) -> Any:
    """Secrets out of any stored text, however deep."""
    if isinstance(value, str):
        return redactor.scrub(value)
    if isinstance(value, dict):
        return {k: scrub_json(v, redactor) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_json(v, redactor) for v in value]
    return value


def _security_findings(db: Any, product_id: str) -> list[dict[str, str]]:
    """Failed results of the product's latest finished security check, worst first."""
    latest = db.scalars(
        select(TestRun.id).where(TestRun.product_id == product_id, TestRun.capability == "security", TestRun.status == "completed")
        .order_by(TestRun.created_at.desc()).limit(1)
    ).first()
    if latest is None:
        return []
    rows = db.scalars(select(TestResult).where(TestResult.run_id == latest, TestResult.status == "failed")).all()
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    return [
        {"name": r.name, "severity": r.severity or "unrated", "code": r.code or "", "description": r.description or ""}
        for r in sorted(rows, key=lambda r: (rank.get((r.severity or "").lower(), 4), r.name))
    ]


class ProductSnapshot(SimpleNamespace):
    """Read by attribute (planning agents) or with .get() (lead agents)."""

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


def _results_snapshot(db: Any, product_id: str) -> dict[str, Any]:
    """The latest run of each check and its results, as the lead agents read them."""
    latest: dict[str, TestRun] = {}
    for run in db.scalars(select(TestRun).where(TestRun.product_id == product_id).order_by(TestRun.created_at.desc())):
        latest.setdefault(run.capability, run)
    rows = db.scalars(select(TestResult).where(TestResult.run_id.in_([r.id for r in latest.values()]))).all()
    rows = sorted(rows, key=lambda r: r.status != "failed")[:500]  # failures first when there are very many
    return {
        "test_results": [
            {"capability": r.capability, "name": r.name, "status": r.status, "severity": r.severity or "medium", "description": r.description or ""}
            for r in rows
        ],
        "assessment": {"checks": [{"key": r.capability, "status": r.status} for r in latest.values()]},
    }


class AgentRuntime:
    """Core runtime engine for AgnoGuard AI agents."""

    @classmethod
    def execute_run(cls, run_id: str) -> None:
        """Executed by the job queue (agent_platform/adapters/job_queue_adapter.py).
        Whatever goes wrong, the run ends in a final state: never left "running" for good."""
        try:
            cls._execute(run_id)
        except Exception as e:  # setup failed (settings, folders, secrets...): record it on the run
            transition(run_id, ("queued", "running"), "failed", error_code="SETUP_ERROR", status_detail="Could not start", error_message=(scrub_text(str(e)) or "")[:2000])

    @classmethod
    def _execute(cls, run_id: str) -> None:
        # Claim: queued -> running, by exactly one worker. A cancelled run is not claimed.
        if not transition(run_id, ("queued",), "running", started_at=utcnow(), status_detail="Running"):
            # Not queued any more. A run still "running" here was interrupted (a restart re-queued its job).
            transition(
                run_id, ("running",), "failed", error_code="INTERRUPTED", status_detail="Interrupted",
                error_message="The run was interrupted before it finished (the application restarted).",
            )  # fmt: skip
            return

        with SessionLocal() as db:
            run = db.get(AgentRun, run_id)
            if run is None:
                return
            agent = AgentRegistry.get(run.agent_id)
            if not agent:
                transition(run_id, ("running",), "failed", error_code="NOT_IMPLEMENTED", status_detail="Not implemented", error_message=f"Agent '{run.agent_id}' has no implementation.")
                return

            # The saved configuration (the product's own, else the global one, else the defaults).
            cfg = effective(db, run.agent_id, run.product_id)
            if not cfg.enabled:
                transition(run_id, ("running",), "failed", error_code="DISABLED", status_detail="Disabled", error_message="This agent is disabled in its configuration.")
                return

            # What the agent may see: the product's own source folder, and nothing else.
            product = db.get(Product, run.product_id) if run.product_id else None
            product_root = workspace.product_dir(product.id) / product.source_root if product and product.source_root else None
            secrets_list = []
            if run.product_id:
                for s in db.scalars(select(ProductSetting).where(ProductSetting.product_id == run.product_id)):
                    val = decrypt(s.value)
                    if val:
                        secrets_list.append(val)

            provider_name = cfg.provider or agent.definition.default_provider
            model_name = resolve_model(cfg, agent.definition.default_model)
            redactor = SecretRedactor(known_secrets=secrets_list)
            deadline = time.monotonic() + settings.agent_run_timeout_s
            state = {"timed_out": False}

            # A read-only snapshot of the product for agents that plan against it (the Testing
            # Agent builds its prompt and plan with app.planner, which needs these fields).
            product_snapshot = None
            if product is not None:
                sb = product.sandbox
                product_snapshot = ProductSnapshot(
                    name=product.name,
                    **_results_snapshot(db, product.id),
                    target={"environment": product.target_environment or "sandbox"},
                    status=product.status,
                    source_root=product.source_root,
                    discovery=product.discovery or {},
                    target_url=product.target_url,
                    target_environment=product.target_environment,
                    target_authorized_at=product.target_authorized_at,
                    sandbox=SimpleNamespace(status=sb.status, url=sb.url) if sb is not None else None,
                    security_findings=_security_findings(db, product.id),
                )

            def should_stop() -> bool:
                if time.monotonic() > deadline:
                    state["timed_out"] = True
                    return True
                return cls._check_cancelled(run_id)

            ctx = ExecutionContext(
                run_id=run.id,
                product_id=run.product_id,
                assessment_id=run.assessment_id,
                owner_id=run.owner_id,
                product_root=product_root,
                target_url=product.target_url if product else None,
                discovery=product.discovery if product and product.discovery else {},
                redactor=redactor,
                is_cancelled=should_stop,
                product_snapshot=product_snapshot,
                # Custom agents: the executor enforces their assigned tools, whatever the agent code does.
                allowed_tools=frozenset(agent._assigned_tools) if hasattr(agent, "_assigned_tools") else None,
            )
            tools = ToolExecutor(record_calls=True)
            model = ModelProviderFactory.get_provider(provider_name=provider_name)
            agent_input = AgentInput(
                agent_id=run.agent_id,
                run_id=run.id,
                product_id=run.product_id,
                params=run.input_payload,
                model=model_name,
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens,
                timeout_s=cfg.timeout_s,
            )

        # Run the agent outside any database transaction.
        start_ts = time.monotonic()
        try:
            output = agent.run(ctx=ctx, tools=tools, model=model, inp=agent_input)
            cls._finish_run(run_id, output, int((time.monotonic() - start_ts) * 1000), redactor, over_time=time.monotonic() > deadline)
        except AgentCancelledException:
            if state["timed_out"]:
                transition(run_id, ("running",), "timed_out", error_code="TIMEOUT", status_detail="Timed out", error_message=f"The run took longer than {settings.agent_run_timeout_s} seconds.")
            else:  # the cancel already set the state; this only makes sure the end is recorded
                transition(run_id, ("running",), "cancelled", status_detail="Cancelled")
        except ModelProviderError as e:
            code = MODEL_ERROR_CODES.get(type(e).__name__, "MODEL_ERROR")
            transition(run_id, ("running",), "failed", error_code=code, status_detail="Model error", error_message=(redactor.scrub(str(e)) or "")[:2000])
        except SecurityViolationError as e:
            transition(run_id, ("running",), "failed", error_code="SECURITY_VIOLATION", status_detail="Blocked by a safety rule", error_message=redactor.scrub(str(e)))
        except Exception as e:
            transition(run_id, ("running",), "failed", error_code="RUNTIME_ERROR", status_detail="Failed", error_message=(redactor.scrub(str(e)) or "")[:2000])

    @staticmethod
    def _check_cancelled(run_id: str) -> bool:
        with SessionLocal() as db:
            return db.scalar(select(AgentRun.status).where(AgentRun.id == run_id)) == "cancelled"

    @staticmethod
    def _finish_run(run_id: str, output: AgentOutput, latency_ms: int, redactor: SecretRedactor, over_time: bool = False) -> None:
        """Record the result, only if the run is still running. A cancel or timeout that came first stands."""
        status = output.status if output.status in AGENT_MAY_REPORT else "failed"
        fields: dict[str, Any] = {
            "output_payload": scrub_json(output.result, redactor),
            "summary": redactor.scrub(output.summary),
            "provider": output.provider,
            "model": output.model,
            "prompt_tokens": output.prompt_tokens,
            "completion_tokens": output.completion_tokens,
            "total_cost_usd": output.total_cost_usd,
            "error_message": redactor.scrub(output.error),
            "status_detail": "Completed" if status == "completed" else "Failed",
        }
        if output.status not in AGENT_MAY_REPORT:
            fields.update(error_code="INVALID_STATUS", error_message=f"The agent reported '{output.status}', which an agent may not set.")
        elif status == "failed":
            fields["error_code"] = output.error_code or "AGENT_FAILED"
        if over_time and status == "completed":  # finished, but after the limit: it did not meet it
            status = "timed_out"
            fields.update(error_code="TIMEOUT", status_detail="Timed out", error_message=f"The run took longer than {settings.agent_run_timeout_s} seconds.")
        if not transition(run_id, ("running",), status, **fields):
            return  # cancelled (or timed out) first: that stays
        with SessionLocal() as db:
            run = db.get(AgentRun, run_id)
            agent_id = run.agent_id if run else None
            db.add(AgentEvalMetric(run_id=run_id, task_completed=(status == "completed"), output_schema_valid=True, latency_ms=latency_ms))
            db.commit()
        hook = _FINISHED_HOOKS.get(agent_id or "")
        if hook is not None:
            try:
                hook(run_id)
            except Exception:
                log.exception("Finished hook for agent %s failed on run %s", agent_id, run_id)
        # Orchestrator resume hook: if this run belonged to a workflow, enqueue a resume job.
        with SessionLocal() as db:
            run = db.get(AgentRun, run_id)
            if run is not None and run.assessment_id:
                from ..orchestration import resume as _orchestrator  # late import: avoid cycles

                _orchestrator.on_agent_run_finished_safely(db, run)


def reconcile_runs() -> int:
    """At startup: a run that is still queued or running but whose job has finished, was lost, or never
    existed can never make progress. End it as failed (ORPHANED) instead of leaving it waiting forever.
    Jobs that were running are re-queued first (jobs.py), so those runs are left for their job to handle."""
    from datetime import UTC, datetime, timedelta  # noqa: PLC0415

    from app.models import Job  # noqa: PLC0415

    fixed = 0
    young = datetime.now(UTC) - timedelta(seconds=60)  # a run being created right now has no job for a moment
    with SessionLocal() as db:
        for run in db.scalars(select(AgentRun).where(AgentRun.status.in_(ACTIVE))).all():
            job = db.get(Job, run.job_id) if run.job_id else None
            created = run.created_at.replace(tzinfo=UTC) if run.created_at.tzinfo is None else run.created_at
            if (job is None and created < young) or (job is not None and job.status in ("succeeded", "failed", "cancelled")):
                if transition(run.id, ACTIVE, "failed", error_code="ORPHANED", status_detail="Lost", error_message="The run's background job ended or was lost before the run finished."):
                    fixed += 1
    return fixed