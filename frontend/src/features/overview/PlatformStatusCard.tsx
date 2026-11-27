import { Badge, Card, Empty } from 'antd';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import type { PlatformComponentStatus } from '@/types/domain';
import { formatRelative } from '@/lib/utils';

const HEALTH_STATUS: Record<PlatformComponentStatus['health'], { status: 'success' | 'warning' | 'error' | 'default'; label: string }> = {
  operational: { status: 'success', label: 'Operational' },
  degraded: { status: 'warning', label: 'Degraded' },
  down: { status: 'error', label: 'Down' },
  unknown: { status: 'default', label: 'Unknown' },
};

export function PlatformStatusCard({ query }: { query: UseQueryResult<Sourced<PlatformComponentStatus[]>, Error> }) {
  return (
    <Card title="Platform status" size="small">
      <QueryState
        query={query}
        isEmpty={(items) => items.length === 0}
        empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No health data" />}
      >
        {(items) => (
          <div className="divide-y">
            {items.map((c) => {
              const meta = HEALTH_STATUS[c.health];
              return (
                <div key={c.id} className="flex items-start justify-between gap-3 py-2 first:pt-0">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <Badge status={meta.status} />
                      <span className="text-sm font-medium">{c.name}</span>
                    </div>
                    {c.detail && <div className="mt-0.5 pl-4 text-xs text-muted-foreground">{c.detail}</div>}
                  </div>
                  <span className="shrink-0 text-xs text-muted-foreground">{meta.label}</span>
                </div>
              );
            })}
            <div className="pt-2 text-[11px] text-muted-foreground">
              Last checked {formatRelative(items.find((c) => c.checkedAt)?.checkedAt)}
            </div>
          </div>
        )}
      </QueryState>
    </Card>
  );
}
