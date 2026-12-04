"""Shared structured-output execution helper for lead and orchestrator agents."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel

from ... import ai_settings
from ...intelligence.structured_output import StructuredOutputError, parse_structured_output
from ..context import ExecutionContext
from ..interface import AgentInput, AgentOutput
from ..models.base import ChatMessage, ModelProvider
from ..models.exceptions import ModelProviderError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def run_structured_agent(
    *,
    ctx: ExecutionContext,
    model: ModelProvider,
    inp: AgentInput,
    system_prompt: str,
    user_prompt: str,
    schema: type[T],
    fallback_fn: Callable[[], T] | None = None,  # kept for signature compatibility; errors are surfaced directly
    summary_fn: Callable[[T], str],
    default_max_tokens: int = 1500,
    default_temperature: float = 0.2,
) -> AgentOutput:
    """Invoke the model, validate JSON against `schema`, and surface any AI error directly."""
    ctx.check_cancelled()
    scrubbed_prompt = ctx.redactor.scrub(user_prompt) or user_prompt
    temperature = default_temperature if inp.temperature is None else inp.temperature
    max_tokens = inp.max_tokens or default_max_tokens

    raw_text = ""
    provider_name = getattr(model, "provider_name", None) or "unknown"
    model_name = inp.model or ai_settings.get_model() or "default"
    prompt_tokens = 0
    completion_tokens = 0
    total_cost_usd = 0.0

    try:
        if hasattr(model, "generate"):
            resp = model.generate(
                model=model_name,
                messages=[
                    ChatMessage(role="system", content=system_prompt),
                    ChatMessage(role="user", content=scrubbed_prompt),
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_s=inp.timeout_s,
            )
            raw_text = getattr(resp, "content", "") or ""
            provider_name = getattr(resp, "provider", None) or provider_name
            model_name = getattr(resp, "model", None) or model_name
            prompt_tokens = getattr(resp, "prompt_tokens", 0) or 0
            completion_tokens = getattr(resp, "completion_tokens", 0) or 0
            total_cost_usd = getattr(resp, "total_cost_usd", 0.0) or 0.0
        else:
            raw = model.complete(scrubbed_prompt, max_tokens=max_tokens, temperature=temperature)  # type: ignore[attr-defined]
            raw_text = getattr(raw, "content", None) or str(raw or "")
            provider_name = getattr(raw, "provider", None) or provider_name
            model_name = getattr(raw, "model", None) or model_name
            prompt_tokens = getattr(raw, "prompt_tokens", 0) or 0
            completion_tokens = getattr(raw, "completion_tokens", 0) or 0
            total_cost_usd = getattr(raw, "total_cost_usd", 0.0) or 0.0

        ctx.check_cancelled()
        parsed = parse_structured_output(raw_text, schema)
    except ModelProviderError as exc:
        msg = str(exc) or "AI model provider returned an error."
        log.warning("AI model error in %s: %s", schema.__name__, msg)
        return AgentOutput(
            status="failed",
            error_code="AI_PROVIDER_ERROR",
            error=msg,
            result={"error": msg},
            summary=f"AI Agent error: {msg}",
            provider=provider_name,
            model=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_cost_usd=total_cost_usd,
        )
    except StructuredOutputError as exc:
        msg = str(exc) or "AI model returned an invalid response format."
        log.warning("AI output validation error in %s: %s", schema.__name__, msg)
        return AgentOutput(
            status="failed",
            error_code="AI_OUTPUT_INVALID",
            error=msg,
            result={"error": msg, "raw_reply": raw_text[:2000]},
            summary=f"AI Agent returned invalid output: {msg}",
            provider=provider_name,
            model=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_cost_usd=total_cost_usd,
        )
    except Exception as exc:
        msg = str(exc) or "Unexpected AI agent error."
        log.exception("Unexpected error in %s", schema.__name__)
        return AgentOutput(
            status="failed",
            error_code="AGENT_ERROR",
            error=msg,
            result={"error": msg},
            summary=f"Agent error: {msg}",
            provider=provider_name,
            model=model_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_cost_usd=total_cost_usd,
        )

    return AgentOutput(
        status="completed",
        result=parsed.model_dump(),
        summary=summary_fn(parsed),
        provider=provider_name,
        model=model_name,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_cost_usd=total_cost_usd,
    )
