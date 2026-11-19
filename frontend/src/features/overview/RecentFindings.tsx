import { ShieldCheck } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { SeverityBadge } from '@/components/ui/status';
import type { Finding, FindingsPage, Severity } from '@/types/domain';
import { formatDateTime, formatRelative } from '@/lib/utils';

const SEVERITY_RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const MAX_ROWS = 6;

function visible(items: Finding[], productId: string | null) {
  return items
    .filter((f) => !productId || f.productId === productId)
    .sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || Date.parse(b.detectedAt) - Date.parse(a.detectedAt))
    .slice(0, MAX_ROWS);
}

export function RecentFindings({ query, productId }: { query: UseQueryResult<Sourced<FindingsPage>, Error>; productId: string | null }) {
  return (
    <Card className="flex flex-col">
      <CardHeader title="Open findings" description="Highest-severity unresolved findings first." />
      <QueryState
        query={query}
        isEmpty={(page) => visible(page.items, productId).length === 0}
        empty={
          <EmptyState
            icon={ShieldCheck}
            title="No open findings"
            description="Findings from testing and security tools will be listed here, ordered by severity."
          />
        }
      >
        {(page) => (
          <ul className="divide-y">
            {visible(page.items, productId).map((f) => (
              <li key={f.id} className="flex items-start gap-3 px-4 py-3">
                <SeverityBadge severity={f.severity} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{f.title}</p>
                  <p className="mt-0.5 truncate text-xs text-muted-foreground">
                    {f.productName} · <span className="font-mono">{f.source}</span> · {f.assessmentId}
                  </p>
                </div>
                <span className="shrink-0 text-xs text-muted-foreground" title={formatDateTime(f.detectedAt)}>
                  {formatRelative(f.detectedAt)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </QueryState>
    </Card>
  );
}
