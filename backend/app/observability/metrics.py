"""Prometheus metrics. Labels are small fixed sets (route templates, provider names, tool names):
never ids, paths with ids, or anything a user typed, so the series count stays bounded."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

REGISTRY = CollectorRegistry()
ProcessCollector(registry=REGISTRY)  # CPU and memory of this process (Linux only; empty elsewhere)

_FAST = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
_SLOW = (0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 1800)


def _c(name: str, doc: str, labels: tuple[str, ...] = ()) -> Counter:
    return Counter(name, doc, labels, registry=REGISTRY)


def _h(name: str, doc: str, labels: tuple[str, ...] = (), buckets: tuple[float, ...] = _FAST) -> Histogram:
    return Histogram(name, doc, labels, buckets=buckets, registry=REGISTRY)


def _g(name: str, doc: str, labels: tuple[str, ...] = ()) -> Gauge:
    return Gauge(name, doc, labels, registry=REGISTRY)


HTTP_SECONDS = _h("agnoguard_http_request_seconds", "API request time (to first response byte)", ("method", "route"))
HTTP_REQUESTS = _c("agnoguard_http_requests", "API requests", ("method", "route", "status"))

AGENT_SECONDS = _h("agnoguard_agent_step_seconds", "Time of one agent step (workflow node or agent run)", ("agent", "status"), _SLOW)

MODEL_SECONDS = _h("agnoguard_model_request_seconds", "Model provider latency", ("provider", "outcome"), _SLOW)
MODEL_REQUESTS = _c("agnoguard_model_requests", "Model calls", ("provider", "outcome"))
MODEL_TOKENS = _c("agnoguard_model_tokens", "Tokens reported by the provider", ("provider", "direction"))
MODEL_COST = _c("agnoguard_model_cost_usd", "Model cost in USD", ("provider", "source"))
PROVIDER_RETRIES = _c("agnoguard_provider_retries", "Retried provider requests", ("provider", "reason"))
CIRCUIT_STATE = _g("agnoguard_circuit_state", "0 closed, 1 half-open, 2 open", ("provider",))
CIRCUIT_REJECTED = _c("agnoguard_circuit_rejected", "Calls refused because the circuit was open", ("provider",))

TOOL_SECONDS = _h("agnoguard_tool_seconds", "Tool execution time", ("tool", "status"), _SLOW)

WORKFLOWS = _c("agnoguard_workflows", "Workflows that reached an end state", ("status",))
RECOVERIES = _c("agnoguard_recovery_events", "Interrupted work that was picked up again or given up", ("kind",))
JOBS = _c("agnoguard_jobs", "Background jobs finished", ("type", "status"))

EVENTS = _c("agnoguard_execution_events", "Execution events stored", ("severity",))
EVENT_DUPLICATES = _c("agnoguard_execution_event_duplicates", "Events delivered again and ignored")
EVENT_DELIVERY_SECONDS = _h("agnoguard_event_delivery_seconds", "From an event being stored to it being written to a live stream")
SSE_STREAMS = _g("agnoguard_sse_streams", "Open live event streams")


class _RuntimeCollector(Collector):
    """Values read at scrape time: database connection pool, job queue, sandbox containers."""

    def collect(self):  # noqa: ANN201
        yield from self._pool()
        yield from self._queue()
        yield from self._sandboxes()

    def _pool(self):  # noqa: ANN202
        from ..db import engine  # noqa: PLC0415

        pool = engine.pool
        g = GaugeMetricFamily("agnoguard_db_connections", "Database pool connections", labels=["state"])
        for state, method in (("in_use", "checkedout"), ("idle", "checkedin"), ("size", "size"), ("overflow", "overflow")):
            fn = getattr(pool, method, None)  # SQLite uses a pool without some of these
            if fn is not None:
                g.add_metric([state], float(fn()))
        yield g

    def _queue(self):  # noqa: ANN202
        from sqlalchemy import func, select  # noqa: PLC0415

        from ..db import SessionLocal  # noqa: PLC0415
        from ..models import Job  # noqa: PLC0415

        g = GaugeMetricFamily("agnoguard_job_queue", "Jobs waiting or running", labels=["status"])
        try:
            with SessionLocal() as db:
                counts = dict(db.execute(select(Job.status, func.count()).where(Job.status.in_(("queued", "running"))).group_by(Job.status)).all())
        except Exception:  # a scrape must not fail because the database is down
            return
        for status in ("queued", "running"):
            g.add_metric([status], float(counts.get(status, 0)))
        yield g

    def _sandboxes(self):  # noqa: ANN202
        from . import sandbox_stats  # noqa: PLC0415

        stats = sandbox_stats.latest()
        up = GaugeMetricFamily("agnoguard_sandbox_stats_available", "1 when container usage could be read from Docker")
        up.add_metric([], 1.0 if stats is not None else 0.0)
        yield up
        if stats is None:
            return
        count = GaugeMetricFamily("agnoguard_sandbox_containers", "Running AgnoGuard containers")
        count.add_metric([], float(len(stats)))
        cpu = GaugeMetricFamily("agnoguard_sandbox_cpu_percent", "CPU used by all AgnoGuard containers")
        cpu.add_metric([], sum(s["cpu"] for s in stats))
        mem = GaugeMetricFamily("agnoguard_sandbox_memory_bytes", "Memory used by all AgnoGuard containers")
        mem.add_metric([], sum(s["memory"] for s in stats))
        yield count
        yield cpu
        yield mem


REGISTRY.register(_RuntimeCollector())


def render() -> bytes:
    return generate_latest(REGISTRY)
