"""Who is executing right now: carried through one thread of work so that model calls, tool runs
and retries can be tied to their assessment without passing ids through every function."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class ExecutionScope:
    assessment_id: str | None = None
    workflow_run_id: str | None = None
    # Same value as the OpenTelemetry trace id (32 hex), so an event links straight to its trace.
    correlation_id: str | None = None
    agent_id: str | None = None
    organization: str | None = None
    task_id: str | None = None
    agent_run_id: str | None = None
    # The job attempt. A step that really runs again after a restart is a new event; the same
    # delivery inside one attempt is not.
    attempt: int = 1


_scope: ContextVar[ExecutionScope] = ContextVar("agnoguard_scope", default=ExecutionScope())  # noqa: B039 (frozen, never mutated)


def current() -> ExecutionScope:
    return _scope.get()


def set_agent(agent_id: str | None, organization: str | None) -> None:
    """Within an open scope: the agent now doing the work (reset when the scope closes)."""
    _scope.set(replace(_scope.get(), agent_id=agent_id, organization=organization))


@contextmanager
def scope(**changes: object) -> Iterator[ExecutionScope]:
    """Narrow the current scope. Values left as None keep what is already set."""
    new = replace(_scope.get(), **{k: v for k, v in changes.items() if v is not None})  # type: ignore[arg-type]
    token = _scope.set(new)
    try:
        yield new
    finally:
        _scope.reset(token)
