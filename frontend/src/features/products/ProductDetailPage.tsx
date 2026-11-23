import { useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, ExternalLink, RefreshCw, Trash2 } from 'lucide-react';
import { PlanCard } from '@/features/testing/PlanCard';
import { RunApiTestDialog } from '@/features/testing/RunApiTestDialog';
import { RunDeploymentDialog } from '@/features/testing/RunDeploymentDialog';
import { RunPerformanceTestDialog } from '@/features/testing/RunPerformanceTestDialog';
import { RunSecurityDialog } from '@/features/testing/RunSecurityDialog';
import { RunUiTestDialog } from '@/features/testing/RunUiTestDialog';
import { RunsCard } from '@/features/testing/RunsCard';
import { useDeleteProduct, useProduct, useRediscover } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import type { Product, ProductDiscovery, RunnableCheck } from '@/types/domain';
import { formatRelative } from '@/lib/utils';
import { AssessmentCard } from './AssessmentCard';
import { ProductStatusBadge, SourceIcon } from './ProductBadges';
import { ProductSettingsCard } from './ProductSettingsCard';
import { SandboxCard } from './SandboxCard';
import { TargetCard } from './TargetCard';

export function ProductDetailPage() {
  const { productId = '' } = useParams();
  const query = useProduct(productId);

  if (query.isPending) {
    return (
      <div className="mx-auto max-w-[1200px] space-y-4 p-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="mx-auto max-w-[1200px] p-6">
        <BackLink />
        <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  return <ProductView product={query.data} />;
}

function BackLink() {
  return (
    <Link to="/products" className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="h-4 w-4" /> Products
    </Link>
  );
}

function ProductView({ product }: { product: Product }) {
  const navigate = useNavigate();
  const rediscover = useRediscover(product.id);
  const remove = useDeleteProduct(product.id);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [running, setRunning] = useState<RunnableCheck | null>(null);
  const hasTarget = Boolean(product.target || product.sandbox.url);
  const busy = product.status === 'queued' || product.status === 'processing';
  const d = product.discovery;

  return (
    <div className="mx-auto max-w-[1200px] space-y-6 p-6">
      <div>
        <BackLink />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <SourceIcon type={product.sourceType} />
              <h1 className="text-xl font-semibold tracking-tight">{product.name}</h1>
              <ProductStatusBadge product={product} />
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
              <span>{product.productType}</span>
              {product.repositoryUrl && (
                <a href={product.repositoryUrl} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 hover:text-foreground">
                  {product.repositoryUrl.replace('https://', '')} <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          </div>
          <EditOnly>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => rediscover.mutate(undefined)} disabled={busy || rediscover.isPending || !d}>
                <RefreshCw /> Re-analyse
              </Button>
              <Button variant="ghost" size="sm" className="text-danger hover:bg-danger/10 hover:text-danger" onClick={() => setConfirmDelete(true)} disabled={busy}>
                <Trash2 /> Delete
              </Button>
            </div>
          </EditOnly>
        </div>
      </div>

      {product.status === 'failed' && <Notice tone="danger" title={product.statusDetail ?? 'Failed'} />}
      {(rediscover.isError || remove.isError) && (
        <Notice tone="danger" title={describeError(rediscover.error ?? remove.error).message} />
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <AssessmentCard product={product} onRun={setRunning} />
          <RunsCard productId={product.id} />
          <PlanCard product={product} />
        </div>
        <div className="space-y-6">
          <SandboxCard product={product} />
          <TargetCard product={product} />
          <ProductSettingsCard productId={product.id} />
          {d ? <StackCard d={d} /> : busy ? <Skeleton className="h-40 w-full" /> : null}
        </div>
      </div>

      <RunSecurityDialog product={product} open={running === 'security'} onOpenChange={(o) => setRunning(o ? 'security' : null)} />
      {hasTarget && (
        <>
          <RunUiTestDialog product={product} open={running === 'ui'} onOpenChange={(o) => setRunning(o ? 'ui' : null)} />
          <RunApiTestDialog product={product} open={running === 'api'} onOpenChange={(o) => setRunning(o ? 'api' : null)} />
          <RunDeploymentDialog product={product} open={running === 'deployment'} onOpenChange={(o) => setRunning(o ? 'deployment' : null)} />
          <RunPerformanceTestDialog product={product} open={running === 'performance'} onOpenChange={(o) => setRunning(o ? 'performance' : null)} />
        </>
      )}
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${product.name}?`}
        description="Removes the product and its source files."
        confirmLabel="Delete"
        onConfirm={() => remove.mutate(undefined, { onSuccess: () => navigate('/products') })}
      />
    </div>
  );
}

/** What analysis found, in one compact card. */
function StackCard({ d }: { d: ProductDiscovery }) {
  return (
    <Card>
      <CardHeader title="Stack" actions={<span className="text-xs text-muted-foreground">{formatRelative(d.analyzedAt)}</span>} />
      <div className="space-y-3 p-4">
        {d.languages.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
              {d.languages.map((l, i) => (
                <span key={l.name} style={{ width: `${l.percent}%`, opacity: 1 - i * 0.11 }} className="bg-primary" />
              ))}
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
              {d.languages.slice(0, 5).map((l) => (
                <span key={l.name}>
                  {l.name} <span className="text-muted-foreground">{l.percent}%</span>
                </span>
              ))}
            </div>
          </div>
        )}
        <Row label="Frameworks">
          <Chips items={d.frameworks} />
        </Row>
        <Row label="API spec">
          {d.apiSpecs.length || d.runtimeApiSpec ? (
            <ul className="space-y-1">
              {d.apiSpecs.map((s) => (
                <li key={s.path} className="truncate font-mono text-xs" title={`${s.format} · ${s.operations} operations`}>
                  {s.path}
                </li>
              ))}
              {d.runtimeApiSpec && <li className="truncate font-mono text-xs">{d.runtimeApiSpec}</li>}
            </ul>
          ) : (
            <None />
          )}
        </Row>
        <Row label="Start">
          {d.startCommands.length ? (
            <code className="block truncate font-mono text-xs" title={`${d.startCommands[0].command} (${d.startCommands[0].source})`}>
              {d.startCommands[0].command}
            </code>
          ) : (
            <None />
          )}
        </Row>
        <Row label="Files">
          <span className="text-xs">
            {d.fileCount.toLocaleString()} · {(d.totalBytes / 1024 / 1024).toFixed(1)} MB
          </span>
        </Row>
      </div>
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[76px_1fr] items-start gap-2">
      <span className="pt-0.5 text-xs text-muted-foreground">{label}</span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function Chips({ items, mono }: { items: string[]; mono?: boolean }) {
  const unique = [...new Set(items)];
  if (!unique.length) return <None />;
  return (
    <div className="flex flex-wrap gap-1">
      {unique.map((i) => (
        <Badge key={i} tone="neutral" className={mono ? 'font-mono' : undefined}>
          {i}
        </Badge>
      ))}
    </div>
  );
}

function None() {
  return <span className="text-sm text-muted-foreground">None</span>;
}
