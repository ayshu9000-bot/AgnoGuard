import { Link } from 'react-router-dom';
import { ChevronRight, ClipboardCheck } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { RunStatusBadge, VerdictBadge } from '@/components/ui/status';
import { Tooltip } from '@/components/ui/tooltip';
import { ASSESSMENT_TYPE_LABELS, type Assessment } from '@/types/domain';
import { cn, formatDateTime, formatRelative } from '@/lib/utils';

interface RecentAssessmentsProps {
  query: UseQueryResult<Sourced<Assessment[]>, Error>;
  productId: string | null;
  className?: string;
}

const MAX_ROWS = 6;

function recent(items: Assessment[], productId: string | null) {
  return items
    .filter((a) => !productId || a.productId === productId)
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
    .slice(0, MAX_ROWS);
}

export function RecentAssessments({ query, productId, className }: RecentAssessmentsProps) {
  return (
    <Card className={cn('flex flex-col', className)}>
      <CardHeader
        title="Recent assessments"
        description="Latest runs, their lifecycle status and final policy verdict."
        info="Status is where a run is in its lifecycle. Verdict is the Policy Engine's final decision — PASS, FAIL or INCONCLUSIVE. Missing evidence or a failed tool can never produce PASS."
      />
      <QueryState
        query={query}
        isEmpty={(items) => recent(items, productId).length === 0}
        empty={
          <EmptyState
            icon={ClipboardCheck}
            title="No assessments yet"
            description="Start an assessment to see its status and final policy verdict here."
          />
        }
      >
        {(items, source) => (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  <th scope="col" className="px-4 py-2 font-medium">Assessment</th>
                  <th scope="col" className="px-4 py-2 font-medium">Product</th>
                  <th scope="col" className="px-4 py-2 font-medium">Type</th>
                  <th scope="col" className="px-4 py-2 font-medium">Status</th>
                  <th scope="col" className="px-4 py-2 font-medium">Started</th>
                  <th scope="col" className="px-4 py-2 font-medium">Verdict</th>
                  <th scope="col" className="px-2 py-2"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {recent(items, productId).map((a) => (
                  <tr key={a.id} className="border-b last:border-0 hover:bg-muted/40">
                    <td className="whitespace-nowrap px-4 py-2.5 font-mono text-xs">{a.id}</td>
                    <td className="max-w-[200px] truncate px-4 py-2.5">{a.productName}</td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-muted-foreground">{ASSESSMENT_TYPE_LABELS[a.assessmentType]}</td>
                    <td className="px-4 py-2.5">
                      <RunStatusBadge status={a.status} />
                    </td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-muted-foreground" title={formatDateTime(a.startedAt)}>
                      {a.startedAt ? formatRelative(a.startedAt) : 'Not started'}
                    </td>
                    <td className="px-4 py-2.5">
                      <VerdictBadge verdict={a.verdict} />
                    </td>
                    <td className="px-2 py-2.5 text-right">
                      {source === 'live' && (
                        <Tooltip content="Open product">
                          <Link
                            to={`/products/${encodeURIComponent(a.productId)}`}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                            aria-label={`Open ${a.productName}`}
                          >
                            <ChevronRight className="h-4 w-4" />
                          </Link>
                        </Tooltip>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </QueryState>
    </Card>
  );
}
