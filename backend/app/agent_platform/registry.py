"""Agent Registry for AgnoGuard."""

from typing import TYPE_CHECKING

from ..agents import AGENTS as LEGACY_AGENTS, AgentDef
from .interface import AgentBase, AgentDefinition

if TYPE_CHECKING:
    pass


class AgentRegistry:
    """Central catalog of all agent definitions and implementations."""

    _agents: dict[str, AgentBase] = {}

    @classmethod
    def register(cls, agent: AgentBase) -> None:
        cls._agents[agent.definition.id] = agent

    @classmethod
    def get(cls, agent_id: str) -> AgentBase | None:
        return cls._agents.get(agent_id)

    @classmethod
    def get_definition(cls, agent_id: str) -> AgentDefinition | None:
        if agent_id in cls._agents:
            return cls._agents[agent_id].definition
        # Fallback to legacy definitions if not yet migrated to new interface
        for a in LEGACY_AGENTS:
            if a.id == agent_id:
                return AgentDefinition(
                    id=a.id,
                    name=a.name,
                    category=a.category,
                    summary=a.summary,
                    rule=a.rule,
                    built=a.built,
                    uses_ai=a.uses_ai,
                    inspired_by=a.inspired_by,
                )
        return None

    @classmethod
    def list_all_definitions(cls) -> list[AgentDefinition]:
        defs = {a.definition.id: a.definition for a in cls._agents.values()}
        for a in LEGACY_AGENTS:
            if a.id not in defs:
                defs[a.id] = AgentDefinition(
                    id=a.id,
                    name=a.name,
                    category=a.category,
                    summary=a.summary,
                    rule=a.rule,
                    built=a.built,
                    uses_ai=a.uses_ai,
                    inspired_by=a.inspired_by,
                )
        return list(defs.values())
