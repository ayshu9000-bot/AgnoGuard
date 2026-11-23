import { describe, expect, it } from 'vitest';
import { executionEventSchema } from './events';
import { executionReducer, initialExecutionState } from './reducer';

/** The shapes backend/app/execution.py sends (see tests/test_execution.py). */
const ts = '2026-11-23T10:00:00+00:00';
const events = [
  { type: 'execution.started', id: 'e0', ts, assessmentId: 'asm_1', graph: { nodes: [{ id: 'api', label: 'API', kind: 'tool' }, { id: 'verdict', label: 'Verdict', kind: 'policy' }], edges: [{ source: 'api', target: 'verdict' }] } },
  { type: 'assessment.status', id: 'e1', ts, status: 'running' },
  { type: 'node.status', id: 'e2', ts, nodeId: 'api', status: 'running', message: 'Running' },
  { type: 'tool.started', id: 'e3', ts, nodeId: 'api', callId: 'run_1', toolName: 'schemathesis' },
  { type: 'tool.finished', id: 'e4', ts, callId: 'run_1', outcome: 'succeeded' },
  { type: 'finding.recorded', id: 'e5', ts, nodeId: 'api', findingId: 'res_1', severity: 'critical', title: 'GET /items/{id}' },
  { type: 'node.status', id: 'e6', ts, nodeId: 'api', status: 'failed', message: '1 finding at high or above' },
  { type: 'assessment.status', id: 'e7', ts, status: 'completed', verdict: 'fail' },
];

describe('events from the backend', () => {
  it('are all accepted by the Studio, none dropped', () => {
    for (const e of events) expect(executionEventSchema.safeParse(e).success, JSON.stringify(e)).toBe(true);
  });

  it('build the real picture: failed check, one finding, verdict FAIL', () => {
    const state = events.reduce((s, e) => executionReducer(s, { type: 'event', event: executionEventSchema.parse(e) }), initialExecutionState);
    expect(state.status).toBe('completed');
    expect(state.verdict).toBe('fail');
    expect(state.nodes.api.status).toBe('failed');
    expect(state.findings).toHaveLength(1);
    expect(state.toolCalls.run_1.outcome).toBe('succeeded');
    expect(state.rejectedEvents).toBe(0);
  });
});
