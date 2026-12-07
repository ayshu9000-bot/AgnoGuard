import type { ReactNode } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, FlaskConical, Info, Loader2, Plug, type LucideIcon } from 'lucide-react';
import { describeError } from '@/api/errors';
import type { DataSource } from '@/api/services';
import { cn } from '@/lib/utils';
import { Button } from './button';
import { Tooltip } from './tooltip';

export function Spinner({ className, label = 'Loading' }: { className?: string; label?: string }) {
  return (
    <span role="status" className="inline-flex items-center">
      <Loader2 className={cn('h-4 w-4 animate-spin text-muted-foreground', className)} aria-hidden />
      <span className="sr-only">{label}</span>
    </span>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn('animate-pulse rounded-md bg-muted', className)} />;
}

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ icon: Icon, title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn('flex flex-col items-center justify-center px-6 py-10 text-center', className)}>
      <span className="mb-3 flex h-10 w-10 items-center justify-center rounded-full border bg-muted/60">
        <Icon className="h-5 w-5 text-muted-foreground" aria-hidden />
      </span>
      <h3 className="text-sm font-semibold">{title}</h3>
      {description ? <div className="mt-1 max-w-md text-sm text-muted-foreground">{description}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

interface ErrorStateProps {
  error: unknown;
  onRetry?: () => void;
  compact?: boolean;
}

export function ErrorState({ error, onRetry, compact }: ErrorStateProps) {
  const described = describeError(error);
  const notConfigured = described.kind === 'not-configured';
  const Icon = notConfigured ? Plug : AlertCircle;

  if (compact) {
    return (
      <div
        role={notConfigured ? undefined : 'alert'}
        className={cn(
          'flex items-start gap-2 rounded-md border px-3 py-2.5 text-sm',
          notConfigured ? 'border-dashed bg-muted/40 text-muted-foreground' : 'border-danger/30 bg-danger/5 text-danger',
        )}
      >
        <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <div className="min-w-0 flex-1">
          <span className="font-medium">{described.title}.</span> <span className="opacity-90">{described.message}</span>
        </div>
        {onRetry ? (
          <Button variant="ghost" size="sm" className="-my-1" onClick={onRetry}>
            Retry
          </Button>
        ) : null}
      </div>
    );
  }

  return (
    <EmptyState
      icon={Icon}
      title={described.title}
      description={described.message}
      action={
        onRetry ? (
          <Button variant="outline" size="sm" onClick={onRetry}>
            Retry
          </Button>
        ) : undefined
      }
    />
  );
}

type NoticeTone = 'info' | 'success' | 'warning' | 'danger';

const NOTICE_STYLES: Record<NoticeTone, { icon: LucideIcon; className: string }> = {
  info: { icon: Info, className: 'border-info/25 bg-info/5 [&_svg]:text-info' },
  success: { icon: CheckCircle2, className: 'border-success/25 bg-success/5 [&_svg]:text-success' },
  warning: { icon: AlertTriangle, className: 'border-warning/30 bg-warning/5 [&_svg]:text-warning' },
  danger: { icon: AlertCircle, className: 'border-danger/30 bg-danger/5 [&_svg]:text-danger' },
};

interface NoticeProps {
  tone: NoticeTone;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}

export function Notice({ tone, title, children, action, className }: NoticeProps) {
  const style = NOTICE_STYLES[tone];
  const Icon = style.icon;
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn('flex items-start gap-3 rounded-lg border px-4 py-3 text-sm', style.className, className)}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="font-medium">{title}</div>
        {children ? <div className="mt-0.5 text-muted-foreground">{children}</div> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

/** Explicit label for anything that is not real operational data. */
export function DataSourceBadge({ source }: { source: DataSource | 'simulated' }) {
  if (source === 'live') return null;
  const label = source === 'sample' ? 'Development sample data' : 'Simulated';
  const tip =
    source === 'sample'
      ? 'No backend is connected. These records are fictional placeholders for UI development.'
      : 'Scripted development simulation. No agents or tools actually ran.';
  return (
    <Tooltip content={tip}>
      <span className="inline-flex items-center gap-1 rounded-md border border-dashed border-warning/60 bg-warning/10 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-warning">
        <FlaskConical className="h-3 w-3" aria-hidden />
        {label}
      </span>
    </Tooltip>
  );
}
