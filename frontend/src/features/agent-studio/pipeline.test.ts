import { describe, expect, it } from 'vitest';
import type { CheckKey, WorkflowStep } from '@/types/domain';
import { clean, signature, toDraft, toInput } from './pipeline';

const step = (capability: CheckKey, over: Partial<WorkflowStep> = {}): WorkflowStep => ({
  capability,
  label: capability.toUpperCase(),
  enabled: true,
  options: {},
  runIf: null,
  manual: false,
  state: 'ready',
  reason: null,
  ...over,
});

const after = (capability: CheckKey): WorkflowStep['runIf'] => ({ after: capability, result: 'passed' });

describe('pipeline editor rules', () => {
  it('keeps a condition that points at an enabled check above it', () => {
    const steps = clean(toDraft([step('api'), step('performance', { runIf: after('api') })]));
    expect(steps[1].runIf).toEqual(after('api'));
  });

  it('drops a condition after the order changes so it points downward', () => {
    const steps = clean(toDraft([step('performance', { runIf: after('api') }), step('api')]));
    expect(steps[0].runIf).toBeNull();
  });

  it('drops a condition when the check it points at is turned off', () => {
    const steps = clean(toDraft([step('api', { enabled: false }), step('performance', { runIf: after('api') })]));
    expect(steps[1].runIf).toBeNull();
  });

  it('locks checks that already ran, and only those', () => {
    const d = toDraft([step('api', { state: 'done' }), step('ui', { state: 'running' }), step('performance', { state: 'ready' }), step('security', { state: 'skipped' })]);
    expect(d.map((s) => s.locked)).toEqual([true, true, false, false]);
  });

  it('sends only what the backend accepts', () => {
    const [sent] = toInput(toDraft([step('api', { runIf: null, options: { maxSeconds: 30 } })]));
    expect(Object.keys(sent).sort()).toEqual(['capability', 'enabled', 'options', 'runIf']);
  });

  it('counts order, on/off and conditions as changes, nothing else', () => {
    const base = toDraft([step('api'), step('performance')]);
    expect(signature(base)).toBe(signature(toDraft([step('api', { state: 'done', reason: 'x' }), step('performance')])));
    expect(signature(base)).not.toBe(signature([...base].reverse()));
    expect(signature(base)).not.toBe(signature(toDraft([step('api', { enabled: false }), step('performance')])));
  });
});
