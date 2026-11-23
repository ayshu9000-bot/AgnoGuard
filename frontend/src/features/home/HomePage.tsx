import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronRight, FileText, Plus, Upload, type LucideIcon, ShieldCheck } from 'lucide-react';
import { useProducts } from '@/api/queries';
import { productService } from '@/api/services';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { QueryState } from '@/components/shared/QueryState';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { VerdictBadge } from '@/components/ui/status';
import { AddProductDialog } from '@/features/products/AddProductDialog';
import { AssessmentStatusBadge, SourceIcon } from '@/features/products/ProductBadges';
import type { Product } from '@/types/domain';
import { formatDateTime, formatRelative } from '@/lib/utils';

/** The whole workflow, in three steps. */
export const WORKFLOW: Array<{ icon: LucideIcon; title: string; text: string }> = [
  { icon: Upload, title: 'Add', text: 'GitHub link or ZIP, checks, owner email.' },
  { icon: ShieldCheck, title: 'Check', text: 'Built in a sandbox and tested automatically.' },
  { icon: FileText, title: 'Report', text: 'PASS, FAIL or INCONCLUSIVE, with evidence.' },
];

export function HomePage() {
  const products = useProducts();
  const [adding, setAdding] = useState(false);
  const canAdd = products.data?.source === 'live';

  const addButton = (
    <EditOnly>
      <Button onClick={() => setAdding(true)} disabled={!canAdd}>
        <Plus /> Add product
      </Button>
    </EditOnly>
  );

  return (
    <div className="mx-auto max-w-[1100px] space-y-6 p-6">
      <PageHeader title="Home" actions={addButton} />

      <ol className="grid gap-3 sm:grid-cols-3" aria-label="How it works">
        {WORKFLOW.map((step, i) => (
          <li key={step.title} className="flex items-start gap-3 rounded-lg border bg-card p-4">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold text-primary">{i + 1}</span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-sm font-semibold">
                <step.icon className="h-4 w-4 text-muted-foreground" aria-hidden /> {step.title}
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground">{step.text}</p>
            </div>
          </li>
        ))}
      </ol>

      <Card>
        <CardHeader title="Latest results" />
        <QueryState
          query={products}
          isEmpty={(items) => items.length === 0}
          empty={<EmptyState icon={Upload} title="No products yet" description="Add one to start." action={canAdd ? addButton : undefined} />}
        >
          {(items) => <ResultsTable items={items} />}
        </QueryState>
      </Card>

      <AddProductDialog open={adding} onOpenChange={setAdding} />
    </div>
  );
}

const latest = (p: Product) => Date.parse(p.assessment?.createdAt ?? p.registeredAt);

function ResultsTable({ items }: { items: Product[] }) {
  const navigate = useNavigate();
  const rows = [...items].sort((a, b) => latest(b) - latest(a)).slice(0, 10);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th scope="col" className="px-4 py-2 font-medium">Product</th>
            <th scope="col" className="px-4 py-2 font-medium">Status</th>
            <th scope="col" className="px-4 py-2 font-medium">Verdict</th>
            <th scope="col" className="px-4 py-2 font-medium">Report</th>
            <th scope="col" className="px-4 py-2 font-medium">Updated</th>
            <th scope="col" className="w-8" />
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => {
            const report = p.assessment?.report;
            const files = report?.status === 'done' ? report.files : [];
            return (
              <tr
                key={p.id}
                tabIndex={0}
                onClick={() => navigate(`/products/${p.id}`)}
                onKeyDown={(e) => e.key === 'Enter' && navigate(`/products/${p.id}`)}
                className="cursor-pointer border-b last:border-0 hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none"
              >
                <td className="px-4 py-2.5">
                  <div className="flex items-center gap-2 font-medium">
                    <SourceIcon type={p.sourceType} />
                    <span className="max-w-[260px] truncate">{p.name}</span>
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <AssessmentStatusBadge product={p} />
                </td>
                <td className="px-4 py-2.5">
                  <VerdictBadge verdict={p.assessment?.verdict ?? null} />
                </td>
                <td className="px-4 py-2.5" onClick={(e) => e.stopPropagation()}>
                  {files.length ? (
                    <span className="flex gap-2">
                      {files.map((f) => (
                        <a
                          key={f.kind}
                          href={productService.reportUrl(report!.id, f.kind)}
                          target="_blank"
                          rel="noreferrer"
                          className="text-xs font-medium text-primary hover:underline"
                        >
                          {f.kind.toUpperCase()}
                        </a>
                      ))}
                    </span>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </td>
                <td className="whitespace-nowrap px-4 py-2.5 text-xs text-muted-foreground" title={formatDateTime(new Date(latest(p)).toISOString())}>
                  {formatRelative(new Date(latest(p)).toISOString())}
                </td>
                <td className="pr-3 text-right">
                  <Link to={`/products/${p.id}`} aria-label={`Open ${p.name}`} className="text-muted-foreground hover:text-foreground">
                    <ChevronRight className="h-4 w-4" />
                  </Link>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
