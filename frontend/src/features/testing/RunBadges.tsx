import { Loader2 } from 'lucide-react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import type { TestResultStatus, TestRunStatus } from '@/types/domain';

const RUN: Record<TestRunStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: 'Queued', tone: 'neutral' },
  running: { label: 'Running', tone: 'primary' },
  completed: { label: 'Completed', tone: 'success' },
  error: { label: 'Could not finish', tone: 'danger' },
  blocked: { label: 'Could not start', tone: 'warning' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
  'needs-input': { label: 'Waiting for you', tone: 'warning' },
};

/** A finished run's honest outcome: passed, failed, inconclusive or partially tested (from the run's coverage). */
const OUTCOME: Record<string, BadgeTone> = { passed: 'success', failed: 'danger', inconclusive: 'warning', partial: 'warning' };

export function RunStatusPill({ status, summary }: { status: TestRunStatus; summary?: Record<string, unknown> | null }) {
  const outcome = status === 'completed' && typeof summary?.outcome === 'string' ? summary.outcome : null;
  if (outcome && OUTCOME[outcome] && typeof summary?.outcomeLabel === 'string') {
    return <Badge tone={OUTCOME[outcome]}>{summary.outcomeLabel}</Badge>;
  }
  const m = RUN[status];
  return (
    <Badge tone={m.tone}>
      {status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
      {m.label}
    </Badge>
  );
}

const RESULT: Record<TestResultStatus, { label: string; tone: BadgeTone }> = {
  passed: { label: 'Passed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  error: { label: 'Error', tone: 'danger' },
  blocked: { label: 'Blocked', tone: 'warning' },
  unsupported: { label: 'Unsupported', tone: 'neutral' },
  inconclusive: { label: 'Inconclusive', tone: 'warning' },
  skipped: { label: 'Skipped', tone: 'neutral' },
};

export function ResultStatusBadge({ status }: { status: TestResultStatus }) {
  const m = RESULT[status];
  return (
    <Badge tone={m.tone} className="min-w-[72px] justify-center">
      {m.label}
    </Badge>
  );
}

export const CAPABILITY_LABELS = { ui: 'UI', api: 'API', performance: 'Performance', security: 'Security', deployment: 'Deployment' } as const;
