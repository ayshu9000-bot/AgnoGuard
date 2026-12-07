import type { ReactNode } from 'react';
import { Handle, Position } from '@xyflow/react';
import { Ban, CheckCircle2, CircleDashed, CircleHelp, Loader2, PauseCircle, XCircle, type LucideIcon } from 'lucide-react';
import type { RunStatus } from '@/types/domain';
import { cn } from '@/lib/utils';
import { KIND_LABELS } from '../workflow/rules';
import type { NodeKind } from '../workflow/types';
import { KIND_VISUALS } from './nodeVisuals';

/**
 * How each run status looks. Every status keeps the node fully visible: a step that hasn't
 * started is drawn with a dashed border, never faded out, so finished graphs stay readable.
 */
const STATUS_LOOK: Record<RunStatus, { card: string; badge: string; icon: LucideIcon; spin?: boolean }> = {
  pending: { card: 'border-dashed border-border', badge: 'text-muted-foreground', icon: CircleDashed },
  planning: { card: 'border-info/70 shadow-[0_0_0_3px_hsl(var(--info)/0.15)]', badge: 'text-info', icon: Loader2, spin: true },
  running: { card: 'border-primary shadow-[0_0_0_4px_hsl(var(--primary)/0.18)]', badge: 'text-primary', icon: Loader2, spin: true },
  awaiting_approval: { card: 'border-warning shadow-[0_0_0_4px_hsl(var(--warning)/0.18)]', badge: 'text-warning', icon: PauseCircle },
  completed: { card: 'border-success/70 bg-success/[0.04]', badge: 'text-success', icon: CheckCircle2 },
  failed: { card: 'border-danger/80 bg-danger/[0.05]', badge: 'text-danger', icon: XCircle },
  inconclusive: { card: 'border-warning/70 bg-warning/[0.05]', badge: 'text-warning', icon: CircleHelp },
  cancelled: { card: 'border-dashed border-muted-foreground/50', badge: 'text-muted-foreground', icon: Ban },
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
  errorCount = 0,
  warningCount = 0,
  footer,
}: NodeShellProps) {
  const visual = KIND_VISUALS[kind];
  const Icon = visual.icon;
  const look = status ? STATUS_LOOK[status] : undefined;
  const StatusIcon = look?.icon;
  const handleClass = '!h-3 !w-3 !border-2 !border-card !bg-muted-foreground';

  return (
    <div
      className={cn(
        'relative w-[260px] rounded-xl border-[1.5px] bg-card text-left shadow-card transition-[box-shadow,border-color,background-color] duration-300 hover:shadow-pop',
        look?.card,
        selected && '!border-primary ring-2 ring-primary/40',
      )}
    >
      <span aria-hidden className={cn('absolute inset-y-2 left-0 w-1 rounded-r-full', visual.stripeClass)} />
      {hasInput && <Handle type="target" position={Position.Left} isConnectable={connectable} className={handleClass} />}
      <div className="flex items-start gap-3 py-3 pl-4 pr-3">
        <span className={cn('flex h-10 w-10 shrink-0 items-center justify-center rounded-lg', visual.iconClass)}>
          <Icon className="h-5 w-5" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{KIND_LABELS[kind]}</div>
          <div className="font-display truncate text-[15px] font-semibold leading-snug text-foreground" title={title}>
            {title || 'Untitled'}
          </div>
          {subtitle && <div className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</div>}
        </div>
        {StatusIcon && (
          <StatusIcon className={cn('mt-0.5 h-5 w-5 shrink-0', look.badge, look.spin && 'animate-spin')} aria-hidden />
        )}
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
      {footer && <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 px-4 py-2">{footer}</div>}
      {hasOutput && <Handle type="source" position={Position.Right} isConnectable={connectable} className={handleClass} />}
    </div>
  );
}

export function NodeChip({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'warning' | 'danger' | 'success' | 'info' }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium',
        tone === 'neutral' && 'bg-muted text-muted-foreground',
        tone === 'info' && 'bg-info/10 text-info',
        tone === 'warning' && 'bg-warning/10 text-warning',
        tone === 'danger' && 'bg-danger/10 text-danger',
        tone === 'success' && 'bg-success/10 text-success',
      )}
    >
      {children}
    </span>
  );
}
