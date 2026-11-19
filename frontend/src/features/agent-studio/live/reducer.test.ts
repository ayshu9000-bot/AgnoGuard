import { describe, expect, it } from 'vitest';
import { executionEventSchema, type ExecutionEvent } from './events';
import { layoutGraph } from './layout';
import { executionReducer, initialExecutionState, type ExecutionState } from './reducer';
import { buildTrace } from './trace';

let seq = 0;
const ts = (s: number) => new Date(Date.UTC(2026, 0, 1, 0, 0, s)).toISOString();
const ev = (e: Record<string, unknown>, second: number): ExecutionEvent => {
  const parsed = executionEventSchema.safeParse({ id: `e${++seq}`, ts: ts(second), ...e });
  if (!parsed.success) throw new Error(parsed.error.message);
  return parsed.data;
};
const apply = (events: ExecutionEvent[]): ExecutionState =>
  events.reduce((s, event) => executionReducer(s, { type: 'event', event }), initialExecutionState);

const graph = {
  nodes: [
    { id: 'plan', label: 'Planning', kind: 'agent', role: 'planning' },
    { id: 'test', label: 'Testing', kind: 'agent', role: 'testing' },
    { id: 'policy', label: 'Policy', kind: 'policy' },
  ],
  edges: [
    { source: 'plan', target: 'test' },
    { source: 'test', target: 'policy' },
  ],
};

describe('executionReducer', () => {
  it('derives node state, handoffs, tool calls and verdict from events only', () => {
    const state = apply([
      ev({ type: 'execution.started', assessmentId: 'A-1', graph }, 0),
      ev({ type: 'node.status', nodeId: 'plan', status: 'running' }, 1),
      ev({ type: 'node.status', nodeId: 'plan', status: 'completed', tokens: { input: 10, output: 5 } }, 4),
      ev({ type: 'handoff', fromNodeId: 'plan', toNodeId: 'test', summary: 'go' }, 5),
      ev({ type: 'tool.started', nodeId: 'test', callId: 'c1', toolName: 'unit-test-runner' }, 6),
      ev({ type: 'tool.finished', callId: 'c1', outcome: 'failed', error: 'timeout' }, 9),
      ev({ type: 'assessment.status', status: 'completed', verdict: 'inconclusive' }, 10),
    ]);

    expect(state.assessmentId).toBe('A-1');
    expect(state.nodes.plan.status).toBe('completed');
    expect(state.nodes.plan.startedAt).toBe(ts(1));
    expect(state.nodes.plan.finishedAt).toBe(ts(4));
    expect(state.nodes.plan.tokens).toEqual({ input: 10, output: 5 });
    expect(state.nodes.test.status).toBe('pending'); // never reported running → stays pending
    expect(state.handoffs).toHaveLength(1);
    expect(state.toolCalls.c1.outcome).toBe('failed');
    expect(state.nodes.test.errors).toEqual(['unit-test-runner: timeout']);
    expect(state.verdict).toBe('inconclusive');
    expect(state.finishedAt).toBe(ts(10));
  });

  it('tracks retries via attempt numbers', () => {
    const state = apply([
      ev({ type: 'execution.started', assessmentId: 'A-2', graph }, 0),
      ev({ type: 'node.status', nodeId: 'test', status: 'running' }, 1),
      ev({ type: 'node.status', nodeId: 'test', status: 'running', attempt: 2 }, 3),
    ]);
    expect(state.nodes.test.attempts).toBe(2);
  });

  it('counts rejected events and resets', () => {
    let state = executionReducer(initialExecutionState, { type: 'rejected' });
    expect(state.rejectedEvents).toBe(1);
    state = executionReducer(state, { type: 'reset' });
    expect(state).toEqual(initialExecutionState);
  });
});

describe('findings and trace', () => {
  const run = () =>
    apply([
      ev({ type: 'execution.started', assessmentId: 'A-3', graph }, 0),
      ev({ type: 'node.status', nodeId: 'plan', status: 'running' }, 1),
      ev({ type: 'tool.started', nodeId: 'plan', callId: 'p1', toolName: 'repo-inspector' }, 2),
      ev({ type: 'tool.finished', callId: 'p1', outcome: 'succeeded' }, 3),
      ev({ type: 'node.status', nodeId: 'plan', status: 'completed' }, 4),
      ev({ type: 'handoff', fromNodeId: 'plan', toNodeId: 'test' }, 5),
      ev({ type: 'node.status', nodeId: 'test', status: 'running' }, 6),
      ev({ type: 'finding.recorded', nodeId: 'test', findingId: 'F1', severity: 'high', title: 'x' }, 7),
      ev({ type: 'finding.recorded', nodeId: 'test', findingId: 'F1', severity: 'high', title: 'x' }, 8),
    ]);

  it('records findings once per findingId', () => {
    expect(run().findings.map((f) => f.findingId)).toEqual(['F1']);
  });

  it('nests steps under the step that handed off, and tools under their step', () => {
    const spans = buildTrace(run());
    expect(spans.map((s) => [s.id, s.depth])).toEqual([
      ['step:plan', 0],
      ['tool:p1', 1],
      ['step:test', 1],
    ]);
    // policy never started, so it is not in the trace
    expect(spans.some((s) => s.nodeId === 'policy')).toBe(false);
  });
});

describe('executionEventSchema', () => {
  it('rejects unknown event types and malformed payloads', () => {
    expect(executionEventSchema.safeParse({ id: 'x', ts: ts(0), type: 'agent.telepathy' }).success).toBe(false);
    expect(executionEventSchema.safeParse({ id: 'x', ts: 'not-a-date', type: 'log', level: 'info', message: 'hi' }).success).toBe(false);
    expect(executionEventSchema.safeParse({ id: 'x', ts: ts(0), type: 'node.status', nodeId: 'n', status: 'teleported' }).success).toBe(false);
  });
});

describe('layoutGraph', () => {
  it('places nodes in columns by longest path', () => {
    const pos = layoutGraph(graph.nodes, graph.edges);
    expect(pos.plan.x).toBe(0);
    expect(pos.test.x).toBeGreaterThan(pos.plan.x);
    expect(pos.policy.x).toBeGreaterThan(pos.test.x);
  });

  it('tolerates cycles and unknown edges', () => {
    const pos = layoutGraph([{ id: 'a' }, { id: 'b' }], [
      { source: 'a', target: 'b' },
      { source: 'b', target: 'a' },
      { source: 'a', target: 'ghost' },
    ]);
    expect(Object.keys(pos).sort()).toEqual(['a', 'b']);
  });
});
