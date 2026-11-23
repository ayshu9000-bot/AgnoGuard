import type { NodeKind } from './types';

export const KIND_LABELS: Record<NodeKind, string> = {
  agent: 'Agent',
  tool: 'Tool',
  mcp: 'MCP server',
  condition: 'Condition',
  approval: 'Approval gate',
  evidence: 'Evidence collection',
  policy: 'Policy engine',
};

/**
 * Allowed connections: source kind → permitted target kinds.
 * - Agents hand off to agents, invoke tools/MCP, branch, request approval or record evidence.
 * - Tools record their output as evidence. MCP nodes grant capabilities and have no outputs.
 * - Evidence feeds the policy engine, which is always terminal.
 */
export const CONNECTION_RULES: Record<NodeKind, readonly NodeKind[]> = {
  agent: ['agent', 'tool', 'mcp', 'condition', 'approval', 'evidence'],
  tool: ['evidence'],
  mcp: [],
  condition: ['agent', 'approval', 'evidence'],
  approval: ['agent', 'tool', 'evidence'],
  evidence: ['policy'],
  policy: [],
};

export const hasOutput = (kind: NodeKind) => CONNECTION_RULES[kind].length > 0;
export const hasInput = (kind: NodeKind) => (Object.keys(CONNECTION_RULES) as NodeKind[]).some((k) => CONNECTION_RULES[k].includes(kind));

type NodeRef = { id: string; data: { kind: NodeKind } };
type EdgeRef = { source: string; target: string };

export type ConnectionCheck = { ok: true } | { ok: false; reason: string };

export function checkConnection(source: NodeRef, target: NodeRef, edges: readonly EdgeRef[]): ConnectionCheck {
  if (source.id === target.id) return { ok: false, reason: 'A node cannot connect to itself.' };

  const allowed = CONNECTION_RULES[source.data.kind];
  if (!allowed.includes(target.data.kind)) {
    const targets = allowed.map((k) => KIND_LABELS[k]).join(', ');
    return {
      ok: false,
      reason: allowed.length
        ? `${KIND_LABELS[source.data.kind]} can only connect to: ${targets}.`
        : `${KIND_LABELS[source.data.kind]} nodes have no outgoing connections.`,
    };
  }

  if (edges.some((e) => e.source === source.id && e.target === target.id)) {
    return { ok: false, reason: 'These nodes are already connected.' };
  }

  if (wouldCreateCycle(source.id, target.id, edges)) {
    return { ok: false, reason: 'This connection would create a loop. Workflows must flow in one direction.' };
  }

  return { ok: true };
}

/** True if adding source→target would close a cycle (i.e. target already reaches source). */
export function wouldCreateCycle(sourceId: string, targetId: string, edges: readonly EdgeRef[]): boolean {
  const outgoing = new Map<string, string[]>();
  for (const e of edges) {
    const list = outgoing.get(e.source);
    if (list) list.push(e.target);
    else outgoing.set(e.source, [e.target]);
  }
  const stack = [targetId];
  const seen = new Set<string>();
  while (stack.length) {
    const current = stack.pop() as string;
    if (current === sourceId) return true;
    if (seen.has(current)) continue;
    seen.add(current);
    for (const next of outgoing.get(current) ?? []) stack.push(next);
  }
  return false;
}
