import { describe, expect, it } from 'vitest';
import type { CheckKey, WorkflowStep } from '@/types/domain';
import { connect, setCondition, setEnabled, START, toGraph, VERDICT } from './graph';
import { toDraft } from './pipeline';

const step = (capability: CheckKey, over: Partial<WorkflowStep> = {}): WorkflowStep => ({
  capability, label: capability, enabled: true, options: {}, runIf: null, manual: false, state: 'ready', reason: null, ...over,
});
const base = () => toDraft([step('api'), step('ui'), step('performance'), step('security')]);
const caps = (s: { capability: string }[]) => s.map((x) => x.capability);

describe('workflow graph', () => {
  it('draws Always from Start and a condition from the check it follows', () => {
    const steps = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'passed' } })]);
    const { edges } = toGraph(steps);
    expect(edges.find((e) => e.target === 'api')?.source).toBe(START);
    expect(edges.find((e) => e.target === 'performance')).toMatchObject({ source: 'api', result: 'passed' });
  });

  it('sends every check that nothing follows to the verdict, and only those', () => {
    const steps = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'passed' } }), step('ui', { enabled: false })]);
    const toVerdict = toGraph(steps).edges.filter((e) => e.target === VERDICT).map((e) => e.source);
    expect(toVerdict).toEqual(['performance']);
  });

  it('places a dependent check one column right of the one it follows', () => {
    const steps = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'not-passed' } })]);
    const x = (id: string) => toGraph(steps).nodes.find((n) => n.id === id)!.position.x;
    expect(x('performance')).toBeGreaterThan(x('api'));
  });

  it('connecting the pass dot of API to Performance sets the condition and the order', () => {
    const r = connect(toDraft([step('performance'), step('api')]), 'api', 'passed', 'performance');
    expect(r.ok && caps(r.steps)).toEqual(['api', 'performance']);
    expect(r.ok && r.steps[1].runIf).toEqual({ after: 'api', result: 'passed' });
  });

  it('connecting from Start makes a check Always', () => {
    const steps = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'passed' } })]);
    const r = connect(steps, START, undefined, 'performance');
    expect(r.ok && r.steps.find((s) => s.capability === 'performance')?.runIf).toBeNull();
  });

  it('refuses a loop, itself, a check that is off, and a connection into Start', () => {
    const chain = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'passed' } })]);
    expect(connect(chain, 'performance', 'passed', 'api')).toEqual({ ok: false, reason: 'Loop' });
    expect(setCondition(base(), 'api', { after: 'api', result: 'passed' }).ok).toBe(false);
    expect(connect(toDraft([step('api', { enabled: false }), step('ui')]), 'api', 'passed', 'ui').ok).toBe(false);
    expect(connect(base(), 'api', 'passed', START).ok).toBe(false);
    expect(connect(base(), 'api', null, 'ui').ok).toBe(false); // needs the pass or fail dot
  });

  it('turning a check off frees the checks that followed it', () => {
    const steps = toDraft([step('api'), step('performance', { runIf: { after: 'api', result: 'passed' } })]);
    const next = setEnabled(steps, 'api', false);
    expect(next.find((s) => s.capability === 'performance')?.runIf).toBeNull();
  });
});
