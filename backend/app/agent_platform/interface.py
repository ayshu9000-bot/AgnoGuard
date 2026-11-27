"""Pure Agent Definition and Execution Interface.

Decoupled from SQLAlchemy, database sessions, and queue frameworks.
Agents can run in background workers, CLI harnesses, unit test mocks, or external orchestrators.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from .context import ExecutionContext
    from .models.base import ModelProvider
    from .tools.base import ToolExecutorProtocol


@dataclass(frozen=True)
class AgentDefinition:
    """Static metadata and specification for an AI agent."""

    id: str
    name: str
    category: str  # planning | testing | security | deployment | monitoring
    summary: str
    rule: str
    built: bool = True
    uses_ai: bool = True
    inspired_by: str | None = None
    default_provider: str | None = None  # None: the system provider
    default_model: str | None = None  # None: the configured model, else the provider default
    supported_tools: list[str] = field(default_factory=list)
    system_prompt: str = ""


@dataclass
class AgentInput:
    """Validated input provided to an agent execution."""

    agent_id: str
    run_id: str
    product_id: str | None
    params: dict[str, Any] = field(default_factory=dict)
    # The settings this run uses (see config.py): the model to call and its limits.
    model: str | None = None
    temperature: float | None = None
    max_tokens: int = 2048
    timeout_s: float = 120.0


@dataclass
class AgentOutput:
    """Validated output produced by an agent execution."""

    status: str  # "completed" | "failed" | "cancelled" | "timed_out"
    result: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_cost_usd: float = 0.0
    error: str | None = None
    error_code: str | None = None  # a stable code for a failure, e.g. AI_OUTPUT_INVALID


class AgentBase(ABC):
    """Abstract base class that all AgnoGuard AI agents must implement."""

    definition: AgentDefinition

    @abstractmethod
    def input_schema(self) -> type[BaseModel]:
        """Pydantic model that validates the agent's input params."""

    @abstractmethod
    def output_schema(self) -> type[BaseModel]:
        """Pydantic model that validates the agent's output result."""

    @abstractmethod
    def run(
        self,
        ctx: "ExecutionContext",
        tools: "ToolExecutorProtocol",
        model: "ModelProvider",
        inp: AgentInput,
    ) -> AgentOutput:
        """Execute the agent computation.
        
        Pure computational execution: zero direct dependency on database sessions or queue rows.
        """
