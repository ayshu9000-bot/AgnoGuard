import type { CheckKey } from '@/types/domain';
import { clean, type Draft } from './pipeline';

/**
 * The workflow as a graph. The real workflow is a list: each check has an order, an on/off
 * switch and at most one condition ("run if X passed / did not pass"). The graph is a view of
 * that list, nothing more:
 *   Start -> check          Always
 *   check [pass] -> check   Run if the first passed
 *   check [fail] -> check   Run if the first did not pass
 * Order is worked out from the connections, so a condition can never point downward.
 */
export const START = 'start';
export const VERDICT = 'verdict';

export type Result = 'passed' | 'not-passed';
export const RESULTS: readonly Result[] = ['passed', 'not-passed'];

export interface GraphNode {
  id: string;
  type: 'start' | 'check' | 'verdict';
  position: { x: number; y: number };
  step?: Draft;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  /** passed / not-passed for a condition, none otherwise. */
  result?: Result;
  /** Decorative: from a check to the verdict. Not editable. */
  fixed?: boolean;
}

const GAP_X = 300;
const GAP_Y = 128;

/** How far from Start a check sits: Always = 0, otherwise one more than the check it follows. */
function depths(steps: Draft[]): Map<CheckKey, number> {
  const by = new Map(steps.map((s) => [s.capability, s]));
  const memo = new Map<CheckKey, number>();
  const walk = (cap: CheckKey, seen: Set<CheckKey>): number => {
    if (memo.has(cap)) return memo.get(cap)!;
    const after = by.get(cap)?.runIf?.after;
    const d = after && !seen.has(after) && by.has(after) ? 1 + walk(after, new Set([...seen, cap])) : 0;
    memo.set(cap, d);
    return d;
  };
  steps.forEach((s) => walk(s.capability, new Set()));
  return memo;
}

export function toGraph(steps: Draft[]): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const depth = depths(steps);
  const columns = new Map<number, Draft[]>();
  for (const s of steps) {
    const d = depth.get(s.capability) ?? 0;
    columns.set(d, [...(columns.get(d) ?? []), s]);
  }
  const last = Math.max(0, ...columns.keys());

  const nodes: GraphNode[] = [{ id: START, type: 'start', position: { x: 0, y: 0 } }];
  for (const [d, column] of columns) {
    column.forEach((step, i) => {
      nodes.push({ id: step.capability, type: 'check', step, position: { x: (d + 1) * GAP_X, y: (i - (column.length - 1) / 2) * GAP_Y } });
    });
  }
  nodes.push({ id: VERDICT, type: 'verdict', position: { x: (last + 2) * GAP_X, y: 0 } });

  const edges: GraphEdge[] = [];
  const hasNext = new Set<CheckKey>();
  for (const s of steps) {
    if (s.runIf) {
      hasNext.add(s.runIf.after);
      edges.push({ id: `${s.runIf.after}:${s.runIf.result}>${s.capability}`, source: s.runIf.after, target: s.capability, result: s.runIf.result });
    } else {
      edges.push({ id: `${START}>${s.capability}`, source: START, target: s.capability });
    }
  }
  for (const s of steps) {
    if (s.enabled && !hasNext.has(s.capability)) edges.push({ id: `${s.capability}>${VERDICT}`, source: s.capability, target: VERDICT, fixed: true });
  }
  return { nodes, edges };
}

/** Put every check after the one it depends on, otherwise keep the current order. */
function reorder(steps: Draft[]): Draft[] {
  const depth = depths(steps);
  const index = new Map(steps.map((s, i) => [s.capability, i]));
  const sorted = [...steps].sort((a, b) => (depth.get(a.capability)! - depth.get(b.capability)!) || index.get(a.capability)! - index.get(b.capability)!);
  return clean(sorted);
}

export type Change = { ok: true; steps: Draft[] } | { ok: false; reason: string };

/** Set one check's condition (null = Always). Refuses a loop or a check that is turned off. */
export function setCondition(steps: Draft[], target: CheckKey, runIf: Draft['runIf']): Change {
  const t = steps.find((s) => s.capability === target);
  if (!t) return { ok: false, reason: 'Unknown step' };
  if (runIf) {
    const src = steps.find((s) => s.capability === runIf.after);
    if (!src || runIf.after === target) return { ok: false, reason: 'Loop' };
    if (!src.enabled) return { ok: false, reason: `${src.label} is off` };
    // Loop: the source already follows the target, directly or through others.
    for (let c: Draft | undefined = src; c; c = c.runIf ? steps.find((s) => s.capability === c!.runIf!.after) : undefined) {
      if (c.capability === target) return { ok: false, reason: 'Loop' };
    }
  }
  return { ok: true, steps: reorder(steps.map((s) => (s.capability === target ? { ...s, runIf } : s))) };
}

/** A connection dragged on the canvas. */
export function connect(steps: Draft[], source: string, handle: string | null | undefined, target: string): Change {
  if (target === START || target === VERDICT || source === VERDICT) return { ok: false, reason: 'Not allowed' };
  if (source === START) return setCondition(steps, target as CheckKey, null);
  if (handle !== 'passed' && handle !== 'not-passed') return { ok: false, reason: 'Pick ✓ or ✕' };
  return setCondition(steps, target as CheckKey, { after: source as CheckKey, result: handle });
}

/** Turning a check off or on. Anything that followed it becomes Always. */
export function setEnabled(steps: Draft[], cap: CheckKey, enabled: boolean): Draft[] {
  return reorder(steps.map((s) => (s.capability === cap ? { ...s, enabled } : s)));
}
