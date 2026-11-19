import type { AgnoEdge, AgnoNode, WorkflowDefinition } from './types';

interface SerializableState {
  workflowId: string;
  name: string;
  version: string;
  nodes: readonly AgnoNode[];
  edges: readonly AgnoEdge[];
}

/** Canvas state → versionable definition. UI-only fields (selection, sizes) are dropped. */
export function toDefinition(state: SerializableState): WorkflowDefinition {
  return {
    schemaVersion: 1,
    id: state.workflowId,
    name: state.name.trim(),
    version: state.version.trim(),
    updatedAt: new Date().toISOString(),
    nodes: state.nodes.map((n) => ({
      id: n.id,
      position: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
      data: n.data,
    })),
    edges: state.edges.map((e) => ({ id: e.id, source: e.source, target: e.target })),
  };
}

export function fromDefinition(definition: WorkflowDefinition): { nodes: AgnoNode[]; edges: AgnoEdge[] } {
  return {
    nodes: definition.nodes.map((n) => ({ id: n.id, type: 'agno' as const, position: { ...n.position }, data: n.data })),
    edges: definition.edges.map((e) => ({ id: e.id, source: e.source, target: e.target })),
  };
}
