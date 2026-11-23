import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/feedback';
import { InfoTip } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';

interface MetricCardProps {
  label: string;
  value: number | null;
  icon: LucideIcon;
  hint: ReactNode;
  info?: string;
  loading?: boolean;
  emphasis?: 'danger' | 'none';
}

export function MetricCard({ label, value, icon: Icon, hint, info, loading, emphasis = 'none' }: MetricCardProps) {
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1 text-xs font-medium text-muted-foreground">
          {label}
          {info ? <InfoTip label={label}>{info}</InfoTip> : null}
        </div>
        <span className="rounded-md border bg-muted/50 p-1.5">
          <Icon className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
        </span>
      </div>
      <div
        className={cn(
          'mt-2 text-2xl font-semibold tabular-nums tracking-tight',
          emphasis === 'danger' && value ? 'text-danger' : undefined,
        )}
      >
        {loading ? <Skeleton className="h-8 w-14" /> : value === null ? <span className="text-muted-foreground">—</span> : value}
      </div>
      <div className="mt-1 truncate text-xs text-muted-foreground">{hint}</div>
    </Card>
  );
}
