"""Calls to model providers: one pooled HTTP client, bounded concurrency, an optional rate limit,
retries with jittered backoff, and a circuit breaker per provider.

Only requests that are safe to send again are retried: the connection was never made, or the
provider said it did not take the request (429, 502, 503, 529). A request that timed out while
waiting for the reply is NOT retried: the provider may have done (and billed) the work.

State is in this process only. AgnoGuard runs as one backend process; with several, each would
keep its own limits (that is when a shared store such as Redis would be needed).
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from urllib.parse import urlparse

import httpx

from ..config import settings
from . import metrics

RETRY_STATUSES = {429, 502, 503, 529}
_STATE_VALUE = {"closed": 0, "half-open": 1, "open": 2}


class CircuitOpenError(httpx.TransportError):
    """The provider failed repeatedly, so calls are refused for a while. Subclasses the httpx
    transport error so every caller already treats it as "couldn't reach the provider"."""


class ProviderBusyError(httpx.TransportError):
    """No free slot (concurrency or rate limit) within the request's time limit."""


class CircuitBreaker:
    def __init__(self, name: str, threshold: int, reset_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.name, self.threshold, self.reset_s, self._clock = name, max(1, threshold), reset_s, clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at = 0.0
        self._probing = False
        self.state = "closed"

    def _set(self, state: str) -> None:
        self.state = state
        metrics.CIRCUIT_STATE.labels(self.name).set(_STATE_VALUE[state])

    def check(self) -> None:
        """Raise when the call must not be made. After the pause, exactly one probe is let through."""
        with self._lock:
            if self.state == "closed":
                return
            if self.state == "open" and self._clock() - self._opened_at >= self.reset_s:
                self._set("half-open")
            if self.state == "half-open" and not self._probing:
                self._probing = True
                return
            wait = max(0, int(self.reset_s - (self._clock() - self._opened_at)))
        metrics.CIRCUIT_REJECTED.labels(self.name).inc()
        raise CircuitOpenError(f"The AI provider failed repeatedly, so calls are paused (retry in about {wait} s).")

    def success(self) -> None:
        with self._lock:
            self._failures, self._probing = 0, False
            if self.state != "closed":
                self._set("closed")

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            self._probing = False
            if self.state == "half-open" or self._failures >= self.threshold:
                self._opened_at = self._clock()
                self._set("open")

    def release(self) -> None:
        """The probe ended without telling us whether the provider works (for example a 429)."""
        with self._lock:
            self._probing = False


class TokenBucket:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self.rate = per_minute / 60.0
        self.capacity = max(1.0, per_minute / 6.0)  # up to ten seconds' worth at once
        self._tokens = self.capacity
        self._clock, self._sleep = clock, sleep
        self._at = clock()
        self._lock = threading.Lock()

    def acquire(self, timeout_s: float) -> bool:
        deadline = self._clock() + timeout_s
        while True:
            with self._lock:
                now = self._clock()
                self._tokens = min(self.capacity, self._tokens + (now - self._at) * self.rate)
                self._at = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return True
                wait = (1 - self._tokens) / self.rate
            if self._clock() + wait > deadline:
                return False
            self._sleep(wait)


class Gate:
    def __init__(self, name: str) -> None:
        self.name = name
        self.breaker = CircuitBreaker(name, settings.circuit_failure_threshold, settings.circuit_reset_s)
        self.slots = threading.BoundedSemaphore(max(1, settings.model_max_concurrency))
        self.bucket = TokenBucket(settings.model_requests_per_minute) if settings.model_requests_per_minute > 0 else None

    @contextmanager
    def slot(self, timeout_s: float) -> Iterator[None]:
        self.breaker.check()
        try:
            if self.bucket is not None and not self.bucket.acquire(timeout_s):
                raise ProviderBusyError("The AI request limit per minute was reached.")
            if not self.slots.acquire(timeout=timeout_s):
                raise ProviderBusyError("Too many AI requests are already running.")
        except ProviderBusyError:
            self.breaker.release()
            raise
        try:
            yield
        finally:
            self.slots.release()


_gates: dict[str, Gate] = {}
_gates_lock = threading.Lock()
_client: httpx.Client | None = None


def gate(provider: str, url: str = "") -> Gate:
    """One gate per provider and host: a broken local model server never blocks the hosted one."""
    host = urlparse(url).netloc if url else ""
    key = f"{provider}@{host}" if host else provider
    with _gates_lock:
        if key not in _gates:
            _gates[key] = Gate(provider)
        return _gates[key]


def reset() -> None:
    """Forget limits and breaker state (tests, and after settings change)."""
    with _gates_lock:
        _gates.clear()


def client() -> httpx.Client:
    """One client for all providers, so connections (and their TLS handshakes) are reused."""
    global _client
    with _gates_lock:
        if _client is None or _client.is_closed:
            _client = httpx.Client(limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30))
        return _client


def close() -> None:
    global _client
    with _gates_lock:
        if _client is not None:
            _client.close()
            _client = None


def post(url: str, *, headers: dict[str, str], json: dict, timeout: float) -> httpx.Response:
    return client().post(url, headers=headers, json=json, timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)))


def backoff_delay(attempt: int, retry_after: str | None = None, base: float = 0.5, cap: float = 20.0) -> float:
    """Exponential backoff with full jitter. A Retry-After from the provider is the minimum wait."""
    delay = random.uniform(0, min(cap, base * (2**attempt)))
    try:
        return max(delay, min(cap, float(retry_after))) if retry_after else delay
    except ValueError:
        return delay


def send(
    provider: str,
    url: str,
    request: Callable[[], httpx.Response],
    *,
    timeout_s: float = 60.0,
    retries: int | None = None,
    on_retry: Callable[[int, str, float], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Make one provider request under its gate. Returns the last response (the caller maps the
    status), or raises the last httpx error."""
    g = gate(provider, url)
    retries = settings.model_retries if retries is None else retries
    attempt = 0
    while True:
        response: httpx.Response | None = None
        error: httpx.HTTPError | None = None
        with g.slot(timeout_s):
            try:
                response = request()
            except httpx.HTTPError as exc:
                error = exc
        if response is None:
            g.breaker.failure()
            retryable = isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
            reason = type(error).__name__
        else:
            if response.status_code >= 500:
                g.breaker.failure()
            elif response.status_code == 429:
                g.breaker.release()
            else:
                g.breaker.success()
            retryable = response.status_code in RETRY_STATUSES
            reason = f"http_{response.status_code}"
        if not retryable or attempt >= retries or g.breaker.state == "open":
            if response is not None:
                return response
            assert error is not None
            raise error
        delay = backoff_delay(attempt, response.headers.get("retry-after") if response is not None else None)
        attempt += 1
        metrics.PROVIDER_RETRIES.labels(provider, reason).inc()
        if on_retry is not None:
            on_retry(attempt, reason, delay)
        sleep(delay)
