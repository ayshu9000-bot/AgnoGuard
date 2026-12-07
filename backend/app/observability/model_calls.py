"""One record for every model call, whichever of AgnoGuard's clients makes it: a trace span (a
Langfuse "generation"), metrics, and, inside an assessment, execution events.

What is recorded: provider, model, prompt version, token counts, latency, cost (and whether it
was reported by the provider or only estimated), retries and errors. The prompt, the reply and
any reasoning are not recorded.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from . import context as scope_context
from . import metrics, tracing
from .sanitize import clean_text

log = logging.getLogger("agnoguard.model_calls")


def prompt_version(system: str | None, explicit: str | None = None) -> str:
    """The prompt's version: the given one, else a fingerprint of the system prompt, so a changed
    prompt shows up as a new version without anyone remembering to bump a number."""
    if explicit:
        return explicit
    return "sys-" + hashlib.sha256((system or "").encode()).hexdigest()[:12]


@dataclass
class ModelCall:
    provider: str
    model: str
    prompt_version: str
    simulated: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    cost_source: str | None = None  # provider | estimate
    tool_calls: int = 0
    retries: int = 0
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def usage(self, input_tokens: Any = None, output_tokens: Any = None, cost_usd: Any = None, cost_source: str | None = None) -> None:
        if isinstance(input_tokens, int):
            self.input_tokens = input_tokens
        if isinstance(output_tokens, int):
            self.output_tokens = output_tokens
        if isinstance(cost_usd, (int, float)):
            self.cost_usd, self.cost_source = float(cost_usd), cost_source or "estimate"

    def fail(self, message: str) -> None:
        self.error = clean_text(message, 500)

    def retry(self, attempt: int, reason: str, delay_s: float) -> None:
        self.retries = attempt
        _event("retry", "retrying", "warning", {"kind": "model", "provider": self.provider, "model": self.model, "attempt": attempt, "reason": reason, "delayMs": int(delay_s * 1000)})


def _event(event_type: str, status: str, severity: str, details: dict[str, Any], duration_ms: int | None = None) -> None:
    sc = scope_context.current()
    if not sc.assessment_id:
        return
    try:
        from ..orchestration.events import emit_scoped  # noqa: PLC0415  (events imports this package)

        emit_scoped(event_type, status=status, severity=severity, details=details, duration_ms=duration_ms)
    except Exception:  # recording must never break the call itself
        log.warning("Couldn't store a %s event", event_type, exc_info=True)


def _record_langsmith(call: ModelCall, seconds: float) -> None:
    """Opt-in, sanitized LangSmith run logging when AGNOGUARD_LANGSMITH_TRACING=true."""
    try:
        from ..config import settings  # noqa: PLC0415

        if not settings.langsmith_tracing or settings.langsmith_api_key is None:
            return
        api_key = settings.langsmith_api_key.get_secret_value().strip()
        if not api_key:
            return
        from langsmith import Client  # noqa: PLC0415

        client = Client(api_key=api_key)
        client.create_run(
            name=f"model.{call.provider}",
            run_type="llm",
            project_name=settings.langsmith_project,
            inputs={"provider": call.provider, "model": call.model, "prompt_version": call.prompt_version},
            outputs={
                "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens,
                "cost_usd": call.cost_usd,
                "latency_ms": int(seconds * 1000),
            },
            error=clean_text(call.error, 300) if call.error else None,
        )
    except Exception:
        log.debug("LangSmith run export skipped", exc_info=True)


@contextmanager
def model_call(provider: str, model: str, *, system: str | None = None, version: str | None = None, simulated: bool = False) -> Iterator[ModelCall]:
    call = ModelCall(provider=provider, model=model, prompt_version=prompt_version(system, version), simulated=simulated)
    base = {"provider": provider, "model": model, "promptVersion": call.prompt_version, **({"simulated": True} if simulated else {})}
    _event("model.invocation.started", "running", "info", base)
    started = time.monotonic()
    with tracing.span(
        f"model {provider}",
        {
            "gen_ai.system": provider,
            "gen_ai.request.model": model,
            "langfuse.observation.type": "generation",
            "langfuse.observation.model.name": model,
            "agnoguard.prompt_version": call.prompt_version,
            "agnoguard.simulated": simulated,
        },
    ) as sp:
        try:
            yield call
        except BaseException as exc:
            call.error = call.error or clean_text(f"{type(exc).__name__}: {exc}", 500)
            raise
        finally:
            seconds = time.monotonic() - started
            outcome = "error" if call.error else "ok"
            attrs: dict[str, Any] = {
                "gen_ai.usage.input_tokens": call.input_tokens,
                "gen_ai.usage.output_tokens": call.output_tokens,
                "agnoguard.retries": call.retries,
                "agnoguard.tool_calls_requested": call.tool_calls,
                "agnoguard.cost_source": call.cost_source,
            }
            if call.cost_usd is not None:
                attrs["langfuse.observation.cost_details"] = json.dumps({"total": call.cost_usd})
            tracing.set_attributes(sp, attrs)
            if call.error:
                tracing.mark_error(sp, call.error)
            if not simulated:  # a stand-in model is never counted as provider traffic
                metrics.MODEL_SECONDS.labels(provider, outcome).observe(seconds)
                metrics.MODEL_REQUESTS.labels(provider, outcome).inc()
                if call.input_tokens:
                    metrics.MODEL_TOKENS.labels(provider, "input").inc(call.input_tokens)
                if call.output_tokens:
                    metrics.MODEL_TOKENS.labels(provider, "output").inc(call.output_tokens)
                if call.cost_usd:
                    metrics.MODEL_COST.labels(provider, call.cost_source or "estimate").inc(call.cost_usd)
            details = {**base, "inputTokens": call.input_tokens, "outputTokens": call.output_tokens, "costUsd": call.cost_usd, "costSource": call.cost_source, "retries": call.retries, "toolCallsRequested": call.tool_calls}
            if call.error:
                _event("model.invocation.failed", "failed", "error", {**details, "error": call.error}, int(seconds * 1000))
            else:
                _event("model.invocation.completed", "completed", "info", details, int(seconds * 1000))
            if not simulated:
                _record_langsmith(call, seconds)
