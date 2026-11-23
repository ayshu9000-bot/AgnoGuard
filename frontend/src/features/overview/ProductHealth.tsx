import { Boxes } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import { Badge } from '@/components/ui/badge';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { VerdictBadge } from '@/components/ui/status';
import { ACTIVE_RUN_STATUSES, type Assessment, type FindingsPage, type Product, type RiskTier } from '@/types/domain';
import { cn, formatRelative } from '@/lib/utils';

const RISK_LABEL: Record<RiskTier, { label: string; tone: 'danger' | 'warning' | 'neutral' }> = {
  tier_1: { label: 'Tier 1', tone: 'danger' },
  tier_2: { label: 'Tier 2', tone: 'warning' },
  tier_3: { label: 'Tier 3', tone: 'neutral' },
};

interface ProductHealthProps {
  products: UseQueryResult<Sourced<Product[]>, Error>;
  assessments: UseQueryResult<Sourced<Assessment[]>, Error>;
  findings: UseQueryResult<Sourced<FindingsPage>, Error>;
  productId: string | null;
}

/**
 * Per-product health derived only from reported data: the latest final verdict,
 * active assessments and open findings. Nothing is scored or estimated here.
 */
export function ProductHealth({ products, assessments, findings, productId }: ProductHealthProps) {
  const assessmentList = assessments.data?.data;
  const findingList = findings.data?.data.items;

  return (
    <Card>
      <CardHeader
        title="Product health"
        description="Latest verdict, active work and open findings for each registered product."
        info="Derived from reported assessments and findings. Open-finding counts reflect the most recent 50 open findings returned by the API."
      />
      <QueryState
        query={products}
        isEmpty={(items) => items.filter((p) => !productId || p.id === productId).length === 0}
        empty={
          <EmptyState icon={Boxes} title="No products registered" description="Products registered in AgnoGuard will appear here with their latest verdict." />
        }
      >
        {(items) => (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  <th scope="col" className="px-4 py-2 font-medium">Product</th>
                  <th scope="col" className="px-4 py-2 font-medium">Environment</th>
                  <th scope="col" className="px-4 py-2 font-medium">Risk tier</th>
                  <th scope="col" className="px-4 py-2 font-medium">Latest verdict</th>
                  <th scope="col" className="px-4 py-2 font-medium">Active</th>
                  <th scope="col" className="px-4 py-2 font-medium">Open findings</th>
                </tr>
              </thead>
              <tbody>
                {items
                  .filter((p) => !productId || p.id === productId)
                  .map((p) => {
                    const runs = assessmentList?.filter((a) => a.productId === p.id) ?? [];
                    const latestFinal = runs
                      .filter((a) => a.verdict && a.completedAt)
                      .sort((a, b) => Date.parse(b.completedAt as string) - Date.parse(a.completedAt as string))[0];
                    const active = runs.filter((a) => ACTIVE_RUN_STATUSES.has(a.status)).length;
                    const open = findingList?.filter((f) => f.productId === p.id) ?? [];
                    const severe = open.filter((f) => f.severity === 'critical' || f.severity === 'high').length;
                    const risk = RISK_LABEL[p.riskTier];

                    return (
                      <tr key={p.id} className="border-b last:border-0 hover:bg-muted/40">
                        <td className="px-4 py-2.5">
                          <div className="font-medium">{p.name}</div>
                          <div className="text-xs text-muted-foreground">{p.productType}</div>
                        </td>
                        <td className="px-4 py-2.5 text-muted-foreground">{p.environment}</td>
                        <td className="px-4 py-2.5">
                          <Badge tone={risk.tone}>{risk.label}</Badge>
                        </td>
                        <td className="px-4 py-2.5">
                          {assessmentList ? (
                            latestFinal ? (
                              <span className="flex items-center gap-2">
                                <VerdictBadge verdict={latestFinal.verdict} />
                                <span className="text-xs text-muted-foreground">{formatRelative(latestFinal.completedAt)}</span>
                              </span>
                            ) : (
                              <span className="text-xs text-muted-foreground">Never assessed</span>
                            )
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 tabular-nums">{assessmentList ? active : '—'}</td>
                        <td className="px-4 py-2.5 tabular-nums">
                          {findingList ? (
                            <span>
                              {open.length}
                              {severe > 0 && <span className={cn('ml-1.5 text-xs font-medium text-danger')}>{severe} critical/high</span>}
                            </span>
                          ) : (
                            '—'
                          )}
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
        )}
      </QueryState>
    </Card>
  );
}
