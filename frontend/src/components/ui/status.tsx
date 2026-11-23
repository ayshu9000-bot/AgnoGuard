import type { Severity, Verdict } from '@/types/domain';
import { cn } from '@/lib/utils';
import { Badge, type BadgeTone } from './badge';
import { Tooltip } from './tooltip';

const VERDICT_META: Record<Verdict, { label: string; className: string; description: string }> = {
  pass: { label: 'PASS', className: 'border-success/40 bg-success text-white', description: 'Every check that applies passed.' },
  fail: { label: 'FAIL', className: 'border-danger/40 bg-danger text-white', description: 'A high or critical problem was found.' },
  inconclusive: {
    label: 'INCONCLUSIVE',
    className: 'border-warning/50 bg-warning/15 text-warning',
    description: 'Something couldn’t be tested.',
  },
};

/** Verdicts use a solid, square style so they're never confused with a status. Fixed rules, never AI. */
export function VerdictBadge({ verdict }: { verdict: Verdict | null }) {
  if (!verdict) return <span className="text-xs text-muted-foreground">—</span>;
  const meta = VERDICT_META[verdict];
  return (
    <Tooltip content={meta.description}>
      <span className={cn('inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-semibold tracking-wide', meta.className)}>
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
