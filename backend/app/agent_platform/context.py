"""Execution Context and Secret Redaction for Agent Invocations.

Ensures strict tenant isolation, secret scrubbing, and cooperative cancellation.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..testing.redact import redact


@dataclass
class SecretRedactor:
    """Collects known product and global secrets to scrub from prompts, tool calls, and logs."""

    known_secrets: list[str] = field(default_factory=list)

    def scrub(self, text: str | None) -> str | None:
        if not text:
            return text
        # 1. Apply generic regex pattern scrubbing (API keys, Bearer tokens, GitHub/AWS credentials)
        scrubbed = redact(text) or text
        # 2. Exact match scrubbing for known custom secrets
        for secret in self.known_secrets:
            if secret and len(secret) >= 4:
                scrubbed = scrubbed.replace(secret, "[REDACTED_SECRET]")
        return scrubbed


@dataclass
class ExecutionContext:
    """Immutable runtime boundary for an agent execution."""

    run_id: str
    product_id: str | None
    assessment_id: str | None
    owner_id: str

    product_root: Path | None = None
    target_url: str | None = None
    discovery: dict[str, Any] = field(default_factory=dict)
    environment: dict[str, str] = field(default_factory=dict)
    # A read-only snapshot of the product's planning fields (status, discovery, target, sandbox),
    # built by the runtime. Agents that plan with app.planner read it; it is never the ORM row.
    product_snapshot: Any | None = None

    redactor: SecretRedactor = field(default_factory=SecretRedactor)
    # Set by the backend only, never by the agent or its arguments.
    # allowed_tools: None = no extra restriction (built-in agents); otherwise the executor refuses anything else.
    # approved_tools: tools a human approval has released for this run (destructive / needs_approval tools).
    allowed_tools: frozenset[str] | None = None
    approved_tools: frozenset[str] = frozenset()
    is_cancelled: Callable[[], bool] = field(default=lambda: False)

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise AgentCancelledException(f"Execution {self.run_id} cancelled.")


class AgentCancelledException(Exception):
    """Raised when an agent execution is cooperatively cancelled."""


class SecurityViolationError(Exception):
    """Raised when an agent attempts cross-product context access or directory traversal."""
