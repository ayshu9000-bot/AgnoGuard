"""OpenTelemetry tracing. Spans are always created (so every assessment has a real trace id);
they leave the machine only when an exporter is configured:

- AGNOGUARD_OTEL_ENDPOINT   an OTLP/HTTP collector, e.g. http://127.0.0.1:4318
- AGNOGUARD_LANGFUSE_HOST + _PUBLIC_KEY + _SECRET_KEY   a (self-hosted) Langfuse, which takes
  the same OTLP spans, so both show the same trace id.

Attributes are sanitized. Prompts, replies and reasoning are never put on a span.
"""

from __future__ import annotations

import base64
import json
import logging
import queue
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import NonRecordingSpan, SpanContext, Status, StatusCode, TraceFlags

from ..config import settings
from . import context as scope_context
from .sanitize import clean_text, sanitize

log = logging.getLogger("agnoguard.tracing")

_provider: TracerProvider | None = None
_lock = threading.Lock()


def _secret(value: Any) -> str:
    return value.get_secret_value().strip() if value is not None else ""


def langfuse_config() -> tuple[str, str] | None:
    """(host, Basic authorization header) when Langfuse is fully configured."""
    host, public, secret = settings.langfuse_host.strip().rstrip("/"), settings.langfuse_public_key.strip(), _secret(settings.langfuse_secret_key)
    if not (host and public and secret):
        return None
    return host, "Basic " + base64.b64encode(f"{public}:{secret}".encode()).decode()


def exporter_targets() -> list[tuple[str, str, dict[str, str]]]:
    """(name, OTLP traces URL, headers) for each configured destination."""
    targets: list[tuple[str, str, dict[str, str]]] = []
    if settings.otel_endpoint.strip():
        targets.append(("otlp", settings.otel_endpoint.strip().rstrip("/") + "/v1/traces", {}))
    lf = langfuse_config()
    if lf:
        targets.append(("langfuse", f"{lf[0]}/api/public/otel/v1/traces", {"Authorization": lf[1], "x-langfuse-ingestion-version": "4"}))
    return targets


def provider() -> TracerProvider:
    global _provider
    with _lock:
        if _provider is None:
            _provider = TracerProvider(resource=Resource.create({"service.name": "agnoguard-backend"}))
            for name, url, headers in exporter_targets():
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter  # noqa: PLC0415

                _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=url, headers=headers, timeout=5)))
                log.info("Traces are exported to %s", name)
        return _provider


def add_processor(processor: SpanProcessor) -> None:
    """Attach another processor (tests use an in-memory one)."""
    provider().add_span_processor(processor)


def _attributes(attrs: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    sc = scope_context.current()
    base = {
        "agnoguard.assessment_id": sc.assessment_id,
        "agnoguard.workflow_id": sc.workflow_run_id,
        "agnoguard.agent_id": sc.agent_id,
        "agnoguard.task_id": sc.task_id,
        "agnoguard.agent_run_id": sc.agent_run_id,
        "langfuse.session.id": sc.assessment_id,
    }
    for key, value in {**base, **(attrs or {})}.items():
        if value is None:
            continue
        clean = sanitize({key.rsplit(".", 1)[-1]: value})[key.rsplit(".", 1)[-1]]
        out[key] = clean if isinstance(clean, (str, bool, int, float)) else json.dumps(clean, default=str)[:2000]
    return out


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None, parent: otel_context.Context | None = None) -> Iterator[trace.Span]:
    tracer = provider().get_tracer("agnoguard")
    # record_exception is off: exception texts can carry secrets. The type and a redacted message are set.
    with tracer.start_as_current_span(name, context=parent, attributes=_attributes(attributes), record_exception=False, set_status_on_exception=False) as sp:
        try:
            yield sp
        except BaseException as exc:
            if type(exc).__name__ != "GraphInterrupt":  # a pause for approval is not an error
                sp.set_attribute("error.type", type(exc).__name__)
                sp.set_status(Status(StatusCode.ERROR, clean_text(str(exc), 300)))
            raise


def set_attributes(sp: trace.Span, attributes: dict[str, Any]) -> None:
    for key, value in _attributes(attributes).items():
        sp.set_attribute(key, value)


def mark_error(sp: trace.Span, message: str) -> None:
    sp.set_status(Status(StatusCode.ERROR, clean_text(message, 300)))


def ids(sp: trace.Span) -> tuple[str, str]:
    ctx = sp.get_span_context()
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


def current_ids() -> tuple[str | None, str | None]:
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None, None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")


def parent_from_ids(trace_id: str | None, span_id: str | None) -> otel_context.Context | None:
    """A parent context rebuilt from stored ids, so work done later (another thread, or after a
    restart) continues the same trace."""
    try:
        t, s = int(str(trace_id), 16), int(str(span_id), 16)
    except (TypeError, ValueError):
        return None
    if not t or not s:
        return None
    return trace.set_span_in_context(NonRecordingSpan(SpanContext(t, s, is_remote=True, trace_flags=TraceFlags(TraceFlags.SAMPLED))))


# ── Evaluation results (Langfuse scores) ──────────────────────────────────────
_scores: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=500)
_score_thread: threading.Thread | None = None


def _send_scores() -> None:
    while True:
        body = _scores.get()
        lf = langfuse_config()
        if lf is None:
            continue
        try:
            r = httpx.post(f"{lf[0]}/api/public/scores", headers={"Authorization": lf[1]}, json=body, timeout=5)
            if r.status_code >= 300:
                log.warning("Langfuse refused a score: HTTP %s", r.status_code)
        except httpx.HTTPError as exc:
            log.warning("Couldn't send a score to Langfuse: %s", type(exc).__name__)


def score(trace_id: str | None, name: str, value: float | str, comment: str | None = None) -> None:
    """Record an evaluation result against a trace. Does nothing without Langfuse; never blocks
    or fails the caller."""
    global _score_thread
    if not trace_id or langfuse_config() is None:
        return
    body: dict[str, Any] = {"traceId": trace_id, "name": name, "value": value, "dataType": "CATEGORICAL" if isinstance(value, str) else "NUMERIC"}
    if comment:
        body["comment"] = clean_text(comment, 500)
    try:
        _scores.put_nowait(body)
    except queue.Full:
        return
    with _lock:
        if _score_thread is None or not _score_thread.is_alive():
            _score_thread = threading.Thread(target=_send_scores, name="agnoguard-scores", daemon=True)
            _score_thread.start()


def flush(timeout_ms: int = 3000) -> None:
    if _provider is not None:
        _provider.force_flush(timeout_ms)


def status() -> dict[str, Any]:
    """What is switched on (shown in monitoring; never includes keys)."""
    return {"exporters": [name for name, _, _ in exporter_targets()], "langfuse": langfuse_config() is not None}
