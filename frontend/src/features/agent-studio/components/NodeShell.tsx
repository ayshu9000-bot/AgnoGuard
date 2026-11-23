import type { ReactNode } from 'react';
import { Handle, Position } from '@xyflow/react';
import type { RunStatus } from '@/types/domain';
import { cn } from '@/lib/utils';
import { KIND_LABELS } from '../workflow/rules';
import type { NodeKind } from '../workflow/types';
import { KIND_VISUALS } from './nodeVisuals';

const STATUS_RING: Partial<Record<RunStatus, string>> = {
  planning: 'border-info',
  running: 'border-primary ring-2 ring-primary/20',
  awaiting_approval: 'border-warning ring-2 ring-warning/20',
  completed: 'border-success/70',
  failed: 'border-danger ring-2 ring-danger/15',
  inconclusive: 'border-warning/70',
  cancelled: 'border-dashed',
};

interface NodeShellProps {
  kind: NodeKind;
  title: string;
  subtitle?: string;
  selected?: boolean;
  hasInput: boolean;
  hasOutput: boolean;
  connectable?: boolean;
  status?: RunStatus;
  muted?: boolean;
  errorCount?: number;
  warningCount?: number;
  footer?: ReactNode;
}

/** Shared visual for builder nodes and live-execution nodes. */
export function NodeShell({
  kind,
  title,
  subtitle,
  selected,
  hasInput,
  hasOutput,
  connectable = true,
  status,
  muted,
  errorCount = 0,
  warningCount = 0,
  footer,
}: NodeShellProps) {
  const visual = KIND_VISUALS[kind];
  const Icon = visual.icon;
  const handleClass = '!h-2.5 !w-2.5 !border-2 !border-card !bg-muted-foreground';

  return (
    <div
      className={cn(
        'relative w-[232px] overflow-hidden rounded-lg border bg-card text-left shadow-card transition-[box-shadow,border-color,opacity]',
        status && STATUS_RING[status],
        selected && 'border-primary ring-2 ring-primary/40',
        muted && 'opacity-60',
      )}
    >
      <span aria-hidden className={cn('absolute inset-y-0 left-0 w-[3px]', visual.stripeClass)} />
      {hasInput && <Handle type="target" position={Position.Left} isConnectable={connectable} className={handleClass} />}
      <div className="flex items-start gap-2.5 py-2.5 pl-3.5 pr-3">
        <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-md', visual.iconClass)}>
          <Icon className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">{KIND_LABELS[kind]}</div>
          <div className="truncate text-sm font-semibold leading-tight">{title || 'Untitled'}</div>
          {subtitle && <div className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</div>}
        </div>
        {errorCount > 0 ? (
          <span
            title={`${errorCount} validation error${errorCount === 1 ? '' : 's'}`}
            className="flex h-5 min-w-[20px] items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold text-white"
          >
            {errorCount}
          </span>
        ) : warningCount > 0 ? (
          <span title={`${warningCount} warning${warningCount === 1 ? '' : 's'}`} className="mt-1 h-2 w-2 rounded-full bg-warning" />
        ) : null}
      </div>
      {footer && <div className="flex flex-wrap items-center gap-1.5 border-t py-1.5 pl-3.5 pr-3">{footer}</div>}
      {hasOutput && <Handle type="source" position={Position.Right} isConnectable={connectable} className={handleClass} />}
    </div>
  );
}

export function NodeChip({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'warning' | 'danger' | 'success' }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded px-1.5 py-px text-[10px] font-medium',
        tone === 'neutral' && 'bg-muted text-muted-foreground',
        tone === 'warning' && 'bg-warning/10 text-warning',
        tone === 'danger' && 'bg-danger/10 text-danger',
        tone === 'success' && 'bg-success/10 text-success',
      )}
    >
      {children}
    </span>
  );
}
