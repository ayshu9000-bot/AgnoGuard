import type { AgentRuntimeState, ComponentHealth, RunStatus, Severity, Verdict } from '@/types/domain';
import { cn } from '@/lib/utils';
import { Badge, type BadgeTone } from './badge';
import { Tooltip } from './tooltip';

interface StatusMeta {
  label: string;
  tone: BadgeTone;
  description: string;
}

export const RUN_STATUS_META: Record<RunStatus, StatusMeta> = {
  pending: { label: 'Pending', tone: 'neutral', description: 'Queued; work has not started yet.' },
  planning: { label: 'Planning', tone: 'info', description: 'The Planning Agent is proposing an execution plan.' },
  awaiting_approval: {
    label: 'Waiting for approval',
    tone: 'warning',
    description: 'Paused until an authorised reviewer approves the next step.',
  },
  running: { label: 'Running', tone: 'primary', description: 'Agents and tools are executing.' },
  completed: { label: 'Completed', tone: 'success', description: 'Execution finished. See the verdict for the outcome.' },
  failed: { label: 'Failed', tone: 'danger', description: 'Execution stopped because of an error.' },
  cancelled: { label: 'Cancelled', tone: 'neutral', description: 'Stopped by a user or policy before completion.' },
  inconclusive: {
    label: 'Inconclusive',
    tone: 'warning',
    description: 'Finished without enough evidence to reach a decision.',
  },
};

export function RunStatusBadge({ status, className }: { status: RunStatus; className?: string }) {
  const meta = RUN_STATUS_META[status];
  return (
    <Tooltip content={meta.description}>
      <span className={cn('inline-flex', className)}>
        <Badge tone={meta.tone}>
          <span
            aria-hidden
            className={cn('h-1.5 w-1.5 rounded-full bg-current', status === 'running' && 'animate-pulse')}
          />
          {meta.label}
        </Badge>
      </span>
    </Tooltip>
  );
}

const VERDICT_META: Record<Verdict, { label: string; className: string; description: string }> = {
  pass: {
    label: 'PASS',
    className: 'border-success/40 bg-success text-white dark:text-slate-950',
    description: 'All required evidence was collected and every policy rule was satisfied.',
  },
  fail: {
    label: 'FAIL',
    className: 'border-danger/40 bg-danger text-white dark:text-slate-950',
    description: 'At least one policy rule was violated.',
  },
  inconclusive: {
    label: 'INCONCLUSIVE',
    className: 'border-warning/50 bg-warning/15 text-warning',
    description: 'Evidence was missing or a tool failed, so no PASS could be issued.',
  },
};

/** Verdicts use a solid, square style so they are never confused with lifecycle status. */
export function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (!verdict) {
    return <span className="text-xs text-muted-foreground">No verdict yet</span>;
  }
  const meta = VERDICT_META[verdict];
  return (
    <Tooltip content={meta.description}>
      <span
        className={cn(
          'inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-semibold tracking-wide',
          meta.className,
        )}
      >
        {meta.label}
      </span>
    </Tooltip>
  );
}

const SEVERITY_META: Record<Severity, { label: string; tone: BadgeTone }> = {
  critical: { label: 'Critical', tone: 'danger' },
  high: { label: 'High', tone: 'danger' },
  medium: { label: 'Medium', tone: 'warning' },
  low: { label: 'Low', tone: 'info' },
  info: { label: 'Info', tone: 'neutral' },
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  const meta = SEVERITY_META[severity];
  return (
    <Badge tone={meta.tone} className={cn('min-w-[64px] justify-center', severity === 'critical' && 'font-semibold')}>
      {meta.label}
    </Badge>
  );
}

export const AGENT_STATE_META: Record<AgentRuntimeState, StatusMeta> = {
  idle: { label: 'Idle', tone: 'neutral', description: 'Available; not assigned to a run.' },
  running: { label: 'Running', tone: 'primary', description: 'Executing an assigned objective.' },
  disabled: { label: 'Disabled', tone: 'neutral', description: 'Turned off by an administrator.' },
  unhealthy: { label: 'Unhealthy', tone: 'danger', description: 'Failing health checks.' },
};

export function AgentStateBadge({ state }: { state: AgentRuntimeState }) {
  const meta = AGENT_STATE_META[state];
  return (
    <Badge tone={meta.tone} title={meta.description}>
      <span aria-hidden className={cn('h-1.5 w-1.5 rounded-full bg-current', state === 'running' && 'animate-pulse')} />
      {meta.label}
    </Badge>
  );
}

export const HEALTH_META: Record<ComponentHealth, { label: string; dot: string }> = {
  operational: { label: 'Operational', dot: 'bg-success' },
  degraded: { label: 'Degraded', dot: 'bg-warning' },
  down: { label: 'Down', dot: 'bg-danger' },
  unknown: { label: 'Unknown', dot: 'bg-muted-foreground/50' },
};
