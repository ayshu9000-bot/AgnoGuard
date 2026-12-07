"""Agent Platform Foundation for AgnoGuard.

A decoupled, generic, multi-product AI agent platform.
"""

from .context import ExecutionContext
from .interface import AgentBase, AgentDefinition, AgentInput, AgentOutput

__all__ = [
    "AgentBase",
    "AgentDefinition",
    "AgentInput",
    "AgentOutput",
    "ExecutionContext",
]
