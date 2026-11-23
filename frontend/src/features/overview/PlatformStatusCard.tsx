import { Activity } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { HEALTH_META } from '@/components/ui/status';
import type { PlatformComponentStatus } from '@/types/domain';
import { cn, formatRelative } from '@/lib/utils';

export function PlatformStatusCard({ query }: { query: UseQueryResult<Sourced<PlatformComponentStatus[]>, Error> }) {
  return (
    <Card className="flex flex-col">
      <CardHeader
        title="Platform status"
        description="Health of AgnoGuard's core services."
        info="Reported by the backend health endpoint and refreshed every minute."
      />
      <QueryState
        query={query}
        isEmpty={(items) => items.length === 0}
        empty={<EmptyState icon={Activity} title="No health data" description="The backend did not report any components." />}
      >
        {(items) => (
          <ul className="divide-y">
            {items.map((c) => {
              const meta = HEALTH_META[c.health];
              return (
                <li key={c.id} className="flex items-start gap-3 px-4 py-2.5">
                  <span className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', meta.dot)} aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium">{c.name}</span>
                      <span className="text-xs text-muted-foreground">{meta.label}</span>
                    </div>
                    {c.detail && <p className="mt-0.5 text-xs text-muted-foreground">{c.detail}</p>}
                  </div>
                </li>
              );
            })}
            <li className="px-4 py-2 text-[11px] text-muted-foreground">
              Last checked {formatRelative(items.find((c) => c.checkedAt)?.checkedAt)}
            </li>
          </ul>
        )}
      </QueryState>
    </Card>
  );
}
