"""Unified Intelligence Service for AgnoGuard.

Coordinates prompt guarding, model provider resolution, structured parsing,
token tracking, and safe error recovery across all agent nodes.
"""

import json
import logging
from typing import Any, TypeVar
from pydantic import BaseModel

from .model_provider import LLMExecutionMetadata, ModelProvider
from .model_registry import get_model_provider
from .prompt_manager import SYSTEM_GUARDRAIL, build_guarded_prompt
from .structured_output import StructuredOutputError, parse_structured_output
from .token_manager import TokenManager, token_manager

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class IntelligenceService:
    """Core intelligence engine interface for LangGraph nodes and agents."""

    def __init__(
        self,
        provider: ModelProvider | None = None,
        tokens: TokenManager | None = None,
    ):
        self._provider = provider
        self._tokens = tokens or token_manager

    def get_provider(self) -> ModelProvider:
        if self._provider is not None:
            return self._provider
        return get_model_provider()

    def ask_structured(
        self,
        task_prompt: str,
        schema: type[T],
        system_instruction: str | None = None,
        untrusted_context: dict[str, Any] | str | None = None,
        run_id: str | None = None,
        max_tokens: int = 2000,
        temperature: float = 0.0,
        timeout_s: float = 60.0,
        allow_retry: bool = True,
    ) -> tuple[T, LLMExecutionMetadata]:
        """Executes structured completion with prompt injection defense, schema validation, and token tracking.

        Returns (validated_pydantic_instance, execution_metadata).
        Raises StructuredOutputError if model fails schema validation after retry.
        """
        provider = self.get_provider()
        
        # Enforce budget before calling
        if run_id:
            self._tokens.check_budget(run_id, estimated_tokens=len(task_prompt) // 4 + max_tokens)

        # Build schema description
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        system = f"{SYSTEM_GUARDRAIL}\n\n{system_instruction or ''}".strip()
        guarded_prompt = build_guarded_prompt(
            task_instructions=task_prompt,
            untrusted_context=untrusted_context,
            output_schema_desc=schema_json,
        )

        # 1st attempt
        raw_reply, meta = _complete_recorded(provider, schema.__name__, guarded_prompt, system, max_tokens, temperature, timeout_s)

        if run_id:
            self._tokens.record_usage(run_id, meta)

        try:
            parsed = parse_structured_output(raw_reply, schema)
            return parsed, meta
        except StructuredOutputError as err:
            if not allow_retry:
                raise

            log.warning("Structured output parse failed: %s. Retrying with error correction.", err)
            # Retry with repair prompt
            repair_prompt = (
                f"{guarded_prompt}\n\n"
                f"CORRECTION REQUIRED:\n"
                f"Your previous output failed validation with the following error:\n{err}\n"
                f"Please fix the format and output strictly valid JSON conforming to the schema:\n{schema_json}"
            )

            raw_reply_2, meta_2 = _complete_recorded(provider, schema.__name__, repair_prompt, system, max_tokens, temperature, timeout_s, retry=True)

            if run_id:
                self._tokens.record_usage(run_id, meta_2)
                # Combine metadata for transparency
                meta.prompt_tokens += meta_2.prompt_tokens
                meta.completion_tokens += meta_2.completion_tokens
                meta.total_tokens += meta_2.total_tokens
                meta.latency_ms += meta_2.latency_ms

            parsed = parse_structured_output(raw_reply_2, schema)
            return parsed, meta


def _complete_recorded(
    provider: ModelProvider,
    purpose: str,
    prompt: str,
    system: str,
    max_tokens: int,
    temperature: float,
    timeout_s: float,
    retry: bool = False,
) -> tuple[str, LLMExecutionMetadata]:
    """provider.complete, plus a `model.invoked` event when it runs inside an assessment.
    The event has metadata only: never the prompt or the reply."""
    import hashlib  # noqa: PLC0415
    import time  # noqa: PLC0415

    from app.orchestration.events import emit_scoped  # noqa: PLC0415

    base = {"purpose": purpose, "promptVersion": "sys-" + hashlib.sha256(system.encode()).hexdigest()[:12], "retry": retry}
    t0 = time.monotonic()
    try:
        reply, meta = provider.complete(prompt=prompt, system=system, max_tokens=max_tokens, temperature=temperature, timeout_s=timeout_s)
    except Exception as exc:
        emit_scoped(
            "model.invoked", status="failed", severity="error", duration_ms=int((time.monotonic() - t0) * 1000),
            details={**base, "provider": type(provider).__name__, "error": str(exc)[:300]},
        )  # fmt: skip
        raise
    emit_scoped(
        "model.invoked", status="completed", duration_ms=meta.latency_ms,
        details={**base, "provider": meta.provider, "model": meta.model, "inputTokens": meta.prompt_tokens, "outputTokens": meta.completion_tokens, "simulated": meta.is_mock},
    )  # fmt: skip
    return reply, meta


# Global default intelligence service
intelligence_service = IntelligenceService()
