"""Token and Budget Manager for AgnoGuard Intelligence.

Enforces per-run and global token budgets, tracks prompt/completion usage, and prevents runaway generation costs.
"""

from dataclasses import dataclass, field
import threading
import time
from typing import Any
from .model_provider import LLMExecutionMetadata


class TokenBudgetExceededError(RuntimeError):
    """Raised when an operation would exceed or has exceeded the allocated token budget."""
    pass


@dataclass
class RunUsageRecord:
    run_id: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_latency_ms: int = 0
    calls_count: int = 0
    budget_limit: int = 50000  # Default 50k tokens per run
    history: list[dict[str, Any]] = field(default_factory=list)


class TokenManager:
    """Thread-safe Token and Budget Manager tracking multi-agent execution."""

    def __init__(self, default_budget_limit: int = 50000):
        self._default_budget = default_budget_limit
        self._runs: dict[str, RunUsageRecord] = {}
        self._lock = threading.Lock()

    def get_or_create_record(self, run_id: str, budget_limit: int | None = None) -> RunUsageRecord:
        with self._lock:
            if run_id not in self._runs:
                self._runs[run_id] = RunUsageRecord(
                    run_id=run_id,
                    budget_limit=budget_limit or self._default_budget,
                )
            return self._runs[run_id]

    def check_budget(self, run_id: str, estimated_tokens: int = 0) -> None:
        """Checks if run has budget available before calling LLM."""
        with self._lock:
            record = self._runs.get(run_id)
            if not record:
                return
            if record.total_tokens + estimated_tokens > record.budget_limit:
                raise TokenBudgetExceededError(
                    f"Run {run_id} token budget exceeded: current={record.total_tokens}, "
                    f"requested={estimated_tokens}, limit={record.budget_limit}"
                )

    def record_usage(self, run_id: str, meta: LLMExecutionMetadata) -> None:
        """Records token usage from an execution metadata instance."""
        with self._lock:
            if run_id not in self._runs:
                self._runs[run_id] = RunUsageRecord(
                    run_id=run_id,
                    budget_limit=self._default_budget,
                )
            rec = self._runs[run_id]
            rec.prompt_tokens += meta.prompt_tokens
            rec.completion_tokens += meta.completion_tokens
            rec.total_tokens += meta.total_tokens
            rec.total_latency_ms += meta.latency_ms
            rec.calls_count += 1
            rec.history.append({
                "provider": meta.provider,
                "model": meta.model,
                "prompt_tokens": meta.prompt_tokens,
                "completion_tokens": meta.completion_tokens,
                "total_tokens": meta.total_tokens,
                "latency_ms": meta.latency_ms,
                "is_mock": meta.is_mock,
                "timestamp": meta.timestamp or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })

    def get_summary(self, run_id: str) -> dict[str, Any]:
        """Returns usage summary dict for a run."""
        with self._lock:
            rec = self._runs.get(run_id)
            if not rec:
                return {
                    "run_id": run_id,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "total_latency_ms": 0,
                    "calls_count": 0,
                    "budget_limit": self._default_budget,
                    "budget_remaining": self._default_budget,
                }
            return {
                "run_id": run_id,
                "prompt_tokens": rec.prompt_tokens,
                "completion_tokens": rec.completion_tokens,
                "total_tokens": rec.total_tokens,
                "total_latency_ms": rec.total_latency_ms,
                "calls_count": rec.calls_count,
                "budget_limit": rec.budget_limit,
                "budget_remaining": max(0, rec.budget_limit - rec.total_tokens),
            }

    def reset(self, run_id: str | None = None) -> None:
        """Resets tracking for testing."""
        with self._lock:
            if run_id:
                self._runs.pop(run_id, None)
            else:
                self._runs.clear()


# Global singleton
token_manager = TokenManager()
