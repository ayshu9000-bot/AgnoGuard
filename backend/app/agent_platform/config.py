"""The settings an agent run really uses: the saved configuration, or the defaults.

Resolution: the product's own configuration wins outright; otherwise the global one
(`product_id` empty); otherwise the defaults below. Everything here is applied at run time.
"""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import ai_settings
from ..models import AgentConfig

PROVIDERS = ("anthropic", "openrouter", "ollama")  # the providers models/factory.py can build


@dataclass(frozen=True)
class AgentSettings:
    enabled: bool = True
    provider: str | None = None  # None: the system provider (AGNOGUARD_AI_PROVIDER)
    model: str | None = None  # None: the agent's own default, else the system model
    temperature: float | None = None  # None: the agent's own choice
    max_tokens: int = 2048
    timeout_s: float = 120.0


DEFAULTS = AgentSettings()


def effective(db: Session, agent_id: str, product_id: str | None = None) -> AgentSettings:
    """The settings for one agent, for runs on `product_id` (or on no product)."""
    scope = AgentConfig.product_id.is_(None) if product_id is None else or_(AgentConfig.product_id == product_id, AgentConfig.product_id.is_(None))
    rows = db.scalars(select(AgentConfig).where(AgentConfig.agent_id == agent_id, scope)).all()
    row = next((r for r in rows if r.product_id == product_id and product_id is not None), None) or next((r for r in rows if r.product_id is None), None)
    if row is None:
        return DEFAULTS
    return AgentSettings(
        enabled=row.enabled,
        provider=row.provider_override or None,
        model=row.model_override or None,
        temperature=row.temperature,
        max_tokens=row.max_tokens,
        timeout_s=row.timeout_s,
    )


def resolve_model(settings: AgentSettings, agent_default: str | None) -> str:
    """The model a run uses: the configured one, else the agent's default, else the provider's default."""
    if settings.model:
        return settings.model
    if agent_default:
        return agent_default
    if settings.provider and settings.provider != ai_settings.get_provider():
        return ai_settings.DEFAULT_MODELS[settings.provider]
    return ai_settings.get_model()
