import { Loader2 } from 'lucide-react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import type { TestResultStatus, TestRunStatus } from '@/types/domain';

const RUN: Record<TestRunStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: 'Queued', tone: 'neutral' },
  running: { label: 'Running', tone: 'primary' },
  completed: { label: 'Completed', tone: 'success' },
  error: { label: 'Tool error', tone: 'danger' },
  blocked: { label: 'Blocked', tone: 'warning' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
};

export function RunStatusPill({ status }: { status: TestRunStatus }) {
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
