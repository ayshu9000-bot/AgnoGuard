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

export type PresetId = 'default' | 'quick' | 'security-first' | 'stop-early';

export const PRESETS: { id: PresetId; name: string; hint: string }[] = [
  { id: 'default', name: 'Standard', hint: 'All checks, one after another.' },
  { id: 'quick', name: 'Quick', hint: 'Only API and Security.' },
  { id: 'security-first', name: 'Security first', hint: 'Security runs before the rest.' },
  { id: 'stop-early', name: 'Stop early', hint: 'Each check runs only if the one before passed.' },
];

const ORDER: Draft['capability'][] = ['api', 'ui', 'performance', 'deployment', 'security'];
const QUICK = new Set<Draft['capability']>(['api', 'security']);

/** A ready-made layout of the same steps. Checks that already ran stay on. Options are kept. */
export function applyPreset(steps: Draft[], preset: PresetId): Draft[] {
  const order = preset === 'security-first' ? ['security', ...ORDER.filter((c) => c !== 'security')] : ORDER;
  const sorted = [...steps].sort((a, b) => order.indexOf(a.capability) - order.indexOf(b.capability));
  const laid: Draft[] = sorted.map((s) => ({ ...s, runIf: null, enabled: s.locked || preset !== 'quick' || QUICK.has(s.capability) }));
  if (preset === 'stop-early') {
    let prev: Draft | undefined;
    for (const s of laid) {
      if (s.enabled && !s.locked && prev) s.runIf = { after: prev.capability, result: 'passed' as const };
      if (s.enabled) prev = s;
    }
  }
  return clean(laid);
}

/** Plain words for where a step stands. */
export const STATE_TEXT: Record<Draft['state'], string> = {
  waiting: 'Waiting for an earlier check',
  ready: 'Will run',
  running: 'Running now',
  done: 'Finished',
  failed: 'Failed',
  blocked: "Can't run yet",
  skipped: 'Skipped',
  cancelled: 'Cancelled',
  'needs-input': 'Waiting for your input',
};

/** What is sent to the backend. */
export const toInput = (steps: Draft[]) => steps.map((s) => ({ capability: s.capability, enabled: s.enabled, options: s.options, runIf: s.runIf }));

/** Order, on/off and conditions only: nothing else counts as a change. */
export const signature = (steps: Draft[]) => JSON.stringify(steps.map((s) => [s.capability, s.enabled, s.runIf]));
