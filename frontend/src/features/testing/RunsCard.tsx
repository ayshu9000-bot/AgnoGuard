import { Link } from 'react-router-dom';
import { History } from 'lucide-react';
import { useProductRuns } from '@/api/queries';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState, ErrorState, Skeleton } from '@/components/ui/feedback';
import type { TestRun } from '@/types/domain';
import { formatDateTime, formatRelative } from '@/lib/utils';
import { CAPABILITY_LABELS, RunStatusPill } from './RunBadges';

export function RunsCard({ productId }: { productId: string }) {
  const runs = useProductRuns(productId);
  return (
    <Card>
      <CardHeader title="Test runs" />
      {runs.isPending ? (
        <div className="p-4">
          <Skeleton className="h-16 w-full" />
        </div>
      ) : runs.isError ? (
        <div className="p-4">
          <ErrorState error={runs.error} compact />
        </div>
      ) : runs.data.length === 0 ? (
        <EmptyState icon={History} title="No runs yet" description="Start a test above." className="py-8" />
      ) : (
        <ul className="divide-y">
          {runs.data.map((r) => (
            <li key={r.id}>
              <Link to={`/runs/${r.id}`} className="flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-muted/40">
                <span className="w-24 shrink-0 font-medium">{CAPABILITY_LABELS[r.capability]}</span>
                <RunStatusPill status={r.status} summary={r.summary} />
                <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{summaryLine(r)}</span>
                <span className="shrink-0 text-xs text-muted-foreground" title={formatDateTime(r.createdAt)}>
                  {formatRelative(r.createdAt)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function summaryLine(r: TestRun): string {
  const s = r.summary as { passed?: number; failed?: number; errors?: number; p95Ms?: number; rps?: number; errorRate?: number; pages?: number; brokenPages?: number; jsErrors?: number; critical?: number; high?: number; medium?: number; low?: number; findings?: number } | null;
  if (r.status === 'completed' && s && r.capability === 'deployment') return `${s.failed ?? 0} gaps · ${s.passed ?? 0} ready`;
  if (r.status === 'completed' && s && r.capability === 'security') {
    const parts = (['critical', 'high', 'medium', 'low'] as const).filter((k) => s[k]).map((k) => `${s[k]} ${k}`);
    return parts.length ? parts.join(' · ') : 'No findings';
  }
  if (r.status === 'completed' && s && r.capability === 'ui')
    return `${s.pages ?? 0} pages · ${s.brokenPages ?? 0} broken · ${s.jsErrors ?? 0} JS errors`;
  if (r.status === 'completed' && s && r.capability === 'performance')
    return `p95 ${s.p95Ms ?? '—'} ms · ${s.rps ?? '—'} req/s · ${s.errorRate ?? 0}% errors${s.failed ? ` · ${s.failed} failed` : ''}`;
  if (r.status === 'completed' && s) return `${s.failed ?? 0} failed · ${s.passed ?? 0} passed${s.errors ? ` · ${s.errors} errors` : ''}`;
  return r.statusDetail ?? '';
}
