import type { WorkflowStep } from '@/types/domain';

export type Draft = Pick<WorkflowStep, 'capability' | 'label' | 'enabled' | 'options' | 'runIf' | 'manual' | 'state' | 'reason'> & { locked: boolean };

/** A check that already ran can't be turned off. */
const RAN = new Set(['done', 'failed', 'running', 'cancelled']);

export const toDraft = (steps: WorkflowStep[]): Draft[] => steps.map((s) => ({ ...s, locked: RAN.has(s.state) }));

/** A condition only makes sense for a check that is above and on. Drop the ones that no longer do. */
export function clean(steps: Draft[]): Draft[] {
  return steps.map((s, i) => {
    const above = steps.slice(0, i).find((x) => x.capability === s.runIf?.after);
    return s.runIf && !(above && above.enabled) ? { ...s, runIf: null } : s;
  });
}

/** What is sent to the backend. */
export const toInput = (steps: Draft[]) => steps.map((s) => ({ capability: s.capability, enabled: s.enabled, options: s.options, runIf: s.runIf }));

/** Order, on/off and conditions only: nothing else counts as a change. */
export const signature = (steps: Draft[]) => JSON.stringify(steps.map((s) => [s.capability, s.enabled, s.runIf]));
