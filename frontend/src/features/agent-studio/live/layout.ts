type Ref = { id: string };
type EdgeRef = { source: string; target: string };

/**
 * Deterministic left-to-right layered layout for execution graphs, which arrive
 * from the backend without positions. Column = longest path from a root.
 */
export function layoutGraph(
  nodes: readonly Ref[],
  edges: readonly EdgeRef[],
  gap = { x: 300, y: 130 },
): Record<string, { x: number; y: number }> {
  const ids = nodes.map((n) => n.id);
  const known = new Set(ids);
  const depth = new Map(ids.map((id) => [id, 0]));
  const indegree = new Map(ids.map((id) => [id, 0]));
  const outgoing = new Map<string, string[]>(ids.map((id) => [id, []]));

  for (const e of edges) {
    if (!known.has(e.source) || !known.has(e.target) || e.source === e.target) continue;
    outgoing.get(e.source)?.push(e.target);
    indegree.set(e.target, (indegree.get(e.target) ?? 0) + 1);
  }

  const queue = ids.filter((id) => indegree.get(id) === 0);
  while (queue.length) {
    const id = queue.shift() as string;
    for (const t of outgoing.get(id) ?? []) {
      depth.set(t, Math.max(depth.get(t) ?? 0, (depth.get(id) ?? 0) + 1));
      const remaining = (indegree.get(t) ?? 0) - 1;
      indegree.set(t, remaining);
      if (remaining === 0) queue.push(t);
    }
  }

  const columns = new Map<number, string[]>();
  for (const id of ids) {
    const d = depth.get(id) ?? 0;
    const column = columns.get(d);
    if (column) column.push(id);
    else columns.set(d, [id]);
  }

  const positions: Record<string, { x: number; y: number }> = {};
  for (const [d, column] of columns) {
    column.forEach((id, i) => {
      positions[id] = { x: d * gap.x, y: (i - (column.length - 1) / 2) * gap.y };
    });
  }
  return positions;
}
