import type { ActionKind, AssessmentCheck, CheckKey } from '@/types/domain';

/** Where on the product page each action leads. The sections carry these ids. */
export const ANCHOR: Record<'answer' | 'target' | 'sandbox', string> = {
  answer: 'waiting-for-you',
  target: 'live-url-card',
  sandbox: 'app-box-card',
};

export type ActionStep =
  | { type: 'scroll'; id: string }
  | { type: 'settings' }
  | { type: 'open-run'; runId: string }
  | { type: 'rerun'; capability: CheckKey }
  | { type: 'start-app' }
  | { type: 'none' };

/** What pressing an action does. `check` is the check the action belongs to, when there is one. */
export function resolveAction(kind: ActionKind, check?: Pick<AssessmentCheck, 'key' | 'runId'>): ActionStep {
  switch (kind) {
    case 'answer':
    case 'target':
    case 'sandbox':
      return { type: 'scroll', id: ANCHOR[kind] };
    case 'settings':
      return { type: 'settings' };
    case 'start-app':
      return { type: 'start-app' };
    case 'run':
      return check?.runId ? { type: 'open-run', runId: check.runId } : { type: 'none' };
    case 'rerun':
      return check ? { type: 'rerun', capability: check.key } : { type: 'none' };
    default:
      return { type: 'none' };
  }
}

export const READINESS_ICON_TONE = {
  ok: 'text-success',
  pending: 'text-muted-foreground',
  action: 'text-warning',
  optional: 'text-info',
  na: 'text-muted-foreground',
} as const;
