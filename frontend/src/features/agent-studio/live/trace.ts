import type { RunStatus } from '@/types/domain';
import type { NodeKind } from '../workflow/types';
import type { ExecutionState } from './reducer';

export interface TraceSpan {
  id: string;
  /** Graph node this span belongs to (for selection). */
  nodeId: string;
  label: string;
  type: 'step' | 'tool';
  kind: NodeKind;
  depth: number;
  start: number;
  end: number | null;
  status: RunStatus | 'succeeded' | 'failed' | 'running';
}

/**
 * Builds a parent-child trace from reported events only:
 * - a step's parent is the step that first handed off to it;
 * - tool calls are children of the step that made them.
 * Steps that never started are omitted — the trace shows what happened, not the plan.
 */
export function buildTrace(state: ExecutionState): TraceSpan[] {
  const graph = state.graph;
  if (!graph) return [];

  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const started = graph.nodes.filter((n) => state.nodes[n.id]?.startedAt);
  const startOf = (id: string) => Date.parse(state.nodes[id]?.startedAt ?? '') || Number.POSITIVE_INFINITY;

  const parent = new Map<string, string>();
  for (const h of state.handoffs) {
    if (!parent.has(h.toNodeId) && h.fromNodeId !== h.toNodeId && byId.has(h.fromNodeId)) parent.set(h.toNodeId, h.fromNodeId);
  }

  const children = new Map<string | null, string[]>();
  for (const n of started) {
    let p: string | null = parent.get(n.id) ?? null;
    if (p && !state.nodes[p]?.startedAt) p = null;
    const list = children.get(p) ?? [];
    list.push(n.id);
    children.set(p, list);
  }
  for (const list of children.values()) list.sort((a, b) => startOf(a) - startOf(b));

  const spans: TraceSpan[] = [];
  const visited = new Set<string>();

  const visit = (nodeId: string, depth: number) => {
    if (visited.has(nodeId)) return;
    visited.add(nodeId);
    const node = byId.get(nodeId);
    const runtime = state.nodes[nodeId];
    if (!node || !runtime?.startedAt) return;

    spans.push({
      id: `step:${nodeId}`,
      nodeId,
      label: node.label,
      type: 'step',
      kind: node.kind,
      depth,
      start: Date.parse(runtime.startedAt),
      end: runtime.finishedAt ? Date.parse(runtime.finishedAt) : null,
      status: runtime.status,
    });

    for (const callId of state.toolCallOrder) {
      const call = state.toolCalls[callId];
      if (!call || call.nodeId !== nodeId) continue;
      spans.push({
        id: `tool:${callId}`,
        nodeId,
        label: call.toolName,
        type: 'tool',
        kind: 'tool',
        depth: depth + 1,
        start: Date.parse(call.startedAt),
        end: call.finishedAt ? Date.parse(call.finishedAt) : null,
        status: call.outcome,
      });
    }

    for (const child of children.get(nodeId) ?? []) visit(child, depth + 1);
  };

  for (const root of children.get(null) ?? []) visit(root, 0);
  return spans;
}
