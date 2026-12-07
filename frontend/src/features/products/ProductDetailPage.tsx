import { useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Collapse, Space } from 'antd';
import { ArrowLeft, Code2, ExternalLink, FileCode, Folder, RefreshCw, Trash2 } from 'lucide-react';
import { AutonomousAssessmentPanel } from '@/features/assessment/AutonomousAssessmentPanel';
import { WaitingRuns } from '@/features/testing/NeedsInputCard';
import { RunApiTestDialog } from '@/features/testing/RunApiTestDialog';
import { RunDeploymentDialog } from '@/features/testing/RunDeploymentDialog';
import { RunPerformanceTestDialog } from '@/features/testing/RunPerformanceTestDialog';
import { RunSecurityDialog } from '@/features/testing/RunSecurityDialog';
import { RunUiTestDialog } from '@/features/testing/RunUiTestDialog';
import { useDeleteProduct, useProduct, useRediscover } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import type { Product, ProductDiscovery, RunnableCheck } from '@/types/domain';
import { BuildPanel } from './BuildPanel';
import { ENVIRONMENT_LABELS, ProductStatusBadge, RISK_LABELS, SourceIcon } from './ProductBadges';
import { ProductSettingsDrawer } from './ProductSettingsDrawer';
import { RunCheckCard } from './RunCheckCard';
import { SandboxCard } from './SandboxCard';
import { PlainAnswer } from './PlainAnswer';
import { PreflightCard } from './PreflightCard';
import { UploadProblemsCard } from './UploadProblems';
import { TargetCard } from './TargetCard';

export function ProductDetailPage() {
  const { productId = '' } = useParams();
  const query = useProduct(productId);

  if (query.isPending) {
    return (
      <div className="mx-auto max-w-[1400px] space-y-4 p-6">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="mx-auto max-w-[1400px] p-6">
        <BackLink />
        <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      </div>
    );
  }
  return <ProductView product={query.data} />;
}

function BackLink() {
  return (
    <Link to="/products" className="mb-2 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
      <ArrowLeft className="h-3.5 w-3.5" /> Back to Products
    </Link>
  );
}

function ProductView({ product }: { product: Product }) {
  const navigate = useNavigate();
  const rediscover = useRediscover(product.id);
  const remove = useDeleteProduct(product.id);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [running, setRunning] = useState<RunnableCheck | null>(null);
  const hasTarget = Boolean(product.target || product.sandbox.url);
  const busy = product.status === 'queued' || product.status === 'processing';
  const d = product.discovery;
  const awaitingConfirmation = Boolean(d?.preflight && !d.preflight.confirmed);

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-5">
      {/* A. PRODUCT HEADER */}
      <div className="border-b border-border/60 pb-3">
        <BackLink />
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <SourceIcon type={product.sourceType} />
              <h1 className="text-xl font-bold tracking-tight text-foreground">{product.name}</h1>
              <ProductStatusBadge product={product} />
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              {product.productType && product.productType !== '—' && (
                <>
                  <span className="font-medium text-foreground">{product.productType}</span>
                  <span>·</span>
                </>
              )}
              <span>{ENVIRONMENT_LABELS[product.environment as keyof typeof ENVIRONMENT_LABELS] ?? product.environment}</span>
              <span>·</span>
              <span>{RISK_LABELS[product.riskTier]}</span>
              {product.repositoryUrl && (
                <>
                  <span>·</span>
                  <a
                    href={product.repositoryUrl}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 font-mono text-primary hover:underline"
                  >
                    {product.repositoryUrl.replace('https://', '')} <ExternalLink className="h-3 w-3" />
                  </a>
                </>
              )}
            </div>
          </div>

          {/* Secondary Actions */}
          <EditOnly>
            <Space size="small">
              <Button
                variant="outline"
                size="sm"
                onClick={() => rediscover.mutate(undefined)}
                disabled={busy || rediscover.isPending || !d}
                className="h-8 text-xs"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${rediscover.isPending ? 'animate-spin' : ''}`} />
                <span>Re-analyse</span>
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="h-8 text-xs text-danger hover:bg-danger/10 hover:text-danger"
                onClick={() => setConfirmDelete(true)}
                disabled={busy}
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Delete</span>
              </Button>
            </Space>
          </EditOnly>
        </div>
      </div>

      {product.status === 'failed' && <Notice tone="danger" title={product.statusDetail ?? 'Product processing failed'} />}
      <UploadProblemsCard product={product} />
      {awaitingConfirmation && <PreflightCard product={product} />}
      {product.status === 'ready' && <RunCheckCard productId={product.id} />}
      <WaitingRuns productId={product.id} />
      <PlainAnswer product={product} onOpenSettings={() => setSettingsOpen(true)} />
      {!awaitingConfirmation && <PreflightCard product={product} />}
      {(rediscover.isError || remove.isError) && (
        <Notice tone="danger" title={describeError(rediscover.error ?? remove.error).message} />
      )}

      {/* B & C & D. ORCHESTRATOR WORKSPACE & LIVE EXECUTION */}
      <AutonomousAssessmentPanel product={product} />

      {/* E & F. ESSENTIAL ENVIRONMENT: SANDBOX & LIVE URL */}
      <div className="grid gap-4 md:grid-cols-2">
        <BuildPanel product={product} />
        <div id="app-box-card">
          <SandboxCard product={product} onOpenSettings={() => setSettingsOpen(true)} />
        </div>
        <div id="live-url-card">
          <TargetCard product={product} />
        </div>
      </div>

      {/* G. COLLAPSIBLE TECHNICAL PROFILE & STACK DISCOVERY */}
      {d && (
        <Collapse
          size="small"
          ghost
          className="rounded-lg border bg-card text-xs"
          items={[
            {
              key: 'tech-profile',
              label: (
                <Space size="small">
                  <Code2 className="h-4 w-4 text-primary" />
                  <span className="font-semibold text-foreground">Stack &amp; Application Profile</span>
                  <span className="text-muted-foreground font-normal">
                    ({d.languages.map((l) => l.name).join(', ') || 'Analysed'} · {d.fileCount} files)
                  </span>
                </Space>
              ),
              children: <DiscoveryDetails d={d} />,
            },
          ]}
        />
      )}

      {/* Expandable Settings Drawer */}
      <ProductSettingsDrawer
        productId={product.id}
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
      />

      {/* Manual Check Dialogs */}
      <RunSecurityDialog product={product} open={running === 'security'} onOpenChange={(o) => setRunning(o ? 'security' : null)} />
      <RunDeploymentDialog product={product} open={running === 'deployment'} onOpenChange={(o) => setRunning(o ? 'deployment' : null)} />
      {hasTarget && (
        <>
          <RunUiTestDialog product={product} open={running === 'ui'} onOpenChange={(o) => setRunning(o ? 'ui' : null)} />
          <RunApiTestDialog product={product} open={running === 'api'} onOpenChange={(o) => setRunning(o ? 'api' : null)} />
          <RunPerformanceTestDialog product={product} open={running === 'performance'} onOpenChange={(o) => setRunning(o ? 'performance' : null)} />
        </>
      )}

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${product.name}?`}
        description="Removes the product, all execution records, and local repository files."
        confirmLabel="Delete"
        onConfirm={() => remove.mutate(undefined, { onSuccess: () => navigate('/products') })}
      />
    </div>
  );
}

function DiscoveryDetails({ d }: { d: ProductDiscovery }) {
  return (
    <div className="grid gap-4 md:grid-cols-2 p-2">
      <div className="space-y-3">
        {d.languages.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
              {d.languages.map((l, i) => (
                <span key={l.name} style={{ width: `${l.percent}%`, opacity: 1 - i * 0.12 }} className="bg-primary" />
              ))}
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
              {d.languages.map((l) => (
                <span key={l.name}>
                  {l.name} <span className="text-muted-foreground">{l.percent}%</span>
                </span>
              ))}
            </div>
          </div>
        )}
        <Row label="Layers">
          <span className="text-xs">
            {d.architectureScope === 'full-stack'
              ? 'Full-Stack (Frontend + Backend)'
              : d.architectureScope === 'frontend-only'
                ? 'Frontend only (add a Live URL to test backend APIs)'
                : d.architectureScope === 'backend-only'
                  ? 'Backend / API only (no frontend UI)'
                  : d.applicationType}
          </span>
        </Row>
        <Row label="Frameworks">
          <Chips items={d.frameworks} />
        </Row>
        <Row label="Packages">
          {Object.keys(d.dependencyCounts).length ? (
            <span className="text-xs">
              {Object.entries(d.dependencyCounts)
                .map(([k, v]) => `${v} ${k}`)
                .join(' · ')}
            </span>
          ) : (
            <None />
          )}
        </Row>
        <Row label="Files">
          <span className="text-xs font-mono">
            {d.fileCount.toLocaleString()} files · {(d.totalBytes / 1024 / 1024).toFixed(1)} MB{d.truncated ? ' (partial)' : ''}
          </span>
        </Row>
      </div>

      <div className="space-y-3">
        <Row label="API Specs">
          {d.apiSpecs.length || d.runtimeApiSpec ? (
            <ul className="space-y-1 text-xs">
              {d.apiSpecs.map((s) => (
                <li key={s.path}>
                  <code className="font-mono text-[11px]">{s.path}</code>{' '}
                  <span className="text-muted-foreground">({s.format} · {s.operations} ops)</span>
                </li>
              ))}
              {d.runtimeApiSpec && (
                <li>
                  <code className="font-mono text-[11px]">{d.runtimeApiSpec}</code> <span className="text-muted-foreground">at runtime</span>
                </li>
              )}
            </ul>
          ) : (
            <None />
          )}
        </Row>
        <Row label="Start Command">
          {d.startCommands.length ? (
            <ul className="space-y-1">
              {d.startCommands.map((c) => (
                <li key={c.command + c.source} className="text-xs">
                  <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">{c.command}</code>{' '}
                  <span className="text-[11px] text-muted-foreground">({c.source})</span>
                </li>
              ))}
            </ul>
          ) : (
            <None />
          )}
        </Row>
        <Row label="Detected Tests">
          <Chips items={d.testConfigs.map((t) => t.tool)} />
        </Row>
        <Row label="Containers">
          <Chips items={d.containerFiles} mono />
        </Row>
      </div>

      {d.folderTree && d.folderTree.length > 0 && (
        <div className="md:col-span-2 space-y-1.5 border-t pt-3">
          <div className="text-xs font-medium text-muted-foreground">
            Discovered Folder Structure ({d.folderTree.length} entries)
          </div>
          <div className="max-h-[220px] overflow-y-auto rounded-md border bg-muted/20 p-2.5 font-mono text-[11px]">
            {d.folderTree.map((entry) => {
              const isDir = entry.endsWith('/');
              const depth = entry.replace(/\/$/, '').split('/').length - 1;
              return (
                <div
                  key={entry}
                  className="flex items-center gap-1.5 py-0.5 text-foreground"
                  style={{ paddingLeft: `${depth * 14}px` }}
                >
                  {isDir ? (
                    <Folder className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                  ) : (
                    <FileCode className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  )}
                  <span className={isDir ? 'font-semibold' : ''}>{entry}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[100px_1fr] items-start gap-2 text-xs">
      <span className="pt-0.5 text-muted-foreground">{label}</span>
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
        <Badge key={i} tone="neutral" className={mono ? 'font-mono text-[11px]' : 'text-[11px]'}>
          {i}
        </Badge>
      ))}
    </div>
  );
}

function None() {
  return <span className="text-xs text-muted-foreground">None</span>;
}
