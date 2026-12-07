import { useState } from 'react';
import { Box, FileText, Loader2, Lock, Play, RotateCw, Settings2, Sparkles, Square } from 'lucide-react';
import { useExplainSandbox, useExplainSource, useSandboxLogs, useStartSandbox, useStopSandbox } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { SegmentedControl } from '@/components/ui/segmented-control';
import type { FailureExplanation, Product, ProductSandbox } from '@/types/domain';
import { formatRelative } from '@/lib/utils';

const STATUS: Record<ProductSandbox['status'], { label: string; tone: BadgeTone }> = {
  none: { label: 'Not started', tone: 'neutral' },
  building: { label: 'Building', tone: 'info' },
  starting: { label: 'Starting', tone: 'info' },
  running: { label: 'Running', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  stopped: { label: 'Stopped', tone: 'neutral' },
};

/** The product's app, built and run in an isolated container. */
export function SandboxCard({ product, onOpenSettings }: { product: Product; onOpenSettings?: () => void }) {
  const sb = product.sandbox;
  const start = useStartSandbox(product.id);
  const stop = useStopSandbox(product.id);
  const [showLogs, setShowLogs] = useState(false);
  const busy = sb.status === 'building' || sb.status === 'starting';
  const canStart = sb.available && product.status === 'ready' && !busy;
  const hasLogs = sb.status !== 'none';
  const meta = STATUS[sb.status];

  if (!sb.needed) {
    return (
      <Card>
        <CardHeader title="Sandbox" actions={<Badge tone="neutral">Not needed</Badge>} />
        <p className="p-4 text-sm text-muted-foreground">{sb.detail}</p>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader
        title="Sandbox"
        actions={
          sb.available || sb.status !== 'none' ? (
            <Badge tone={meta.tone}>
              {busy && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
              {meta.label}
            </Badge>
          ) : undefined
        }
      />
      <div className="space-y-3 p-4 text-sm">
        {!sb.available && sb.status === 'none' ? (
          <p className="flex items-center gap-2 text-muted-foreground">
            <Lock className="h-4 w-4 shrink-0" aria-hidden /> {sb.detail ?? 'Docker not available'}
          </p>
        ) : sb.status === 'running' && sb.url ? (
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Box className="h-4 w-4 text-muted-foreground" aria-hidden />
              <a href={sb.url} target="_blank" rel="noreferrer noopener" className="truncate font-mono text-primary hover:underline">
                {sb.url}
              </a>
            </div>
            {sb.detail && <p className="text-xs text-muted-foreground">{sb.detail}</p>}
            {sb.expiresAt && <p className="text-xs text-muted-foreground">Stops {formatRelative(sb.expiresAt)}</p>}
          </div>
        ) : sb.detail ? (
          <p className={sb.status === 'failed' ? 'text-danger' : 'text-muted-foreground'}>{sb.detail}</p>
        ) : (
          <p className="text-muted-foreground">Builds and runs the app in an isolated container.</p>
        )}

        {sb.status === 'failed' && <ExplanationBox productId={product.id} explanation={sb.explanation ?? null} />}

        {(start.isError || stop.isError) && <Notice tone="danger" title={describeError(start.error ?? stop.error).message} />}

        <div className="flex flex-wrap gap-2">
          <EditOnly>
            {busy || sb.status === 'running' ? (
              <Button variant="outline" size="sm" onClick={() => stop.mutate(undefined)} disabled={stop.isPending}>
                <Square /> Stop
              </Button>
            ) : (
              sb.available && (
                <Button size="sm" onClick={() => start.mutate(undefined)} disabled={!canStart || start.isPending}>
                  {sb.status === 'failed' || sb.status === 'stopped' ? <RotateCw /> : <Play />}
                  {sb.status === 'failed' ? 'Retry' : 'Start'}
                </Button>
              )
            )}
          </EditOnly>
          {hasLogs && (
            <Button variant="ghost" size="sm" onClick={() => setShowLogs(true)}>
              <FileText /> Logs
            </Button>
          )}
          {onOpenSettings && (
            <Button variant="ghost" size="sm" onClick={onOpenSettings}>
              <Settings2 /> Environment &amp; Secrets
            </Button>
          )}
        </div>
      </div>
      <LogsDialog
        productId={product.id}
        failed={sb?.status === 'failed'}
        fullStack={sb?.fullStack ?? false}
        explanation={sb?.explanation ?? null}
        open={showLogs}
        onOpenChange={setShowLogs}
      />
    </Card>
  );
}

const OWNER_LABEL = { repo: 'Fix in your repository', agnoguard: 'AgnoGuard limitation', both: 'Fix in repo or AgnoGuard' } as const;

/** AI-written explanation of the failure. Advisory: it never changes any status. */
export function ExplanationBox({
  productId,
  explanation: e,
  subject = 'sandbox',
}: {
  productId: string;
  explanation: FailureExplanation | null;
  /** sandbox: why the build failed. intake: what is wrong with the upload. */
  subject?: 'sandbox' | 'intake';
}) {
  const sandboxAgain = useExplainSandbox(productId);
  const sourceAgain = useExplainSource(productId);
  const again = subject === 'intake' ? sourceAgain : sandboxAgain;
  const retry = (
    <EditOnly>
      <Button variant="ghost" size="sm" onClick={() => again.mutate(undefined)} disabled={again.isPending || e?.status === 'pending'}>
        <Sparkles /> {e ? 'Explain again' : 'Explain'}
      </Button>
    </EditOnly>
  );

  if (again.isError) return <Notice tone="danger" title={describeError(again.error).message} />;
  if (!e) return <div>{retry}</div>;
  if (e.status === 'pending')
    return (
      <p className="flex items-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> {subject === 'intake' ? 'AI is checking the upload…' : 'AI is reading the logs…'}
      </p>
    );
  if (e.status === 'failed' || !e.content)
    return (
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>Couldn't get an AI explanation{e.error ? `: ${e.error}` : ''}.</p>
        {retry}
      </div>
    );

  const c = e.content;
  const rules = e.model === 'Built-in rules';
  return (
    <div className="space-y-2 rounded-md border bg-muted/30 p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
          <Sparkles className="h-3 w-3" aria-hidden /> {rules ? (subject === 'intake' ? 'Upload check' : 'Log check') : 'AI explanation'}
        </span>
        <Badge tone={c.owner === 'agnoguard' ? 'info' : 'warning'}>{OWNER_LABEL[c.owner]}</Badge>
      </div>
      {/* AI output is shown as plain text only. */}
      <p className="font-medium">{c.title}</p>
      <p className="text-muted-foreground">{c.cause}</p>
      {c.evidence && <pre className="whitespace-pre-wrap break-words rounded bg-card p-2 font-mono text-[11px]">{c.evidence}</pre>}
      {c.fix.length > 0 && (
        <ol className="list-decimal space-y-0.5 pl-5 text-muted-foreground">
          {c.fix.map((step, i) => (
            <li key={i}>{step}</li>
          ))}
        </ol>
      )}
      <div className="flex items-center justify-between">
        <span className="text-[11px] text-muted-foreground">
          {rules ? `Built-in rules · AI unavailable: ${e.error ?? 'unknown'}` : `${e.model} · may be wrong, check the logs`}
        </span>
        {retry}
      </div>
    </div>
  );
}

export function LogsDialog({
  productId,
  failed,
  explanation,
  fullStack = false,
  open,
  onOpenChange,
}: {
  fullStack?: boolean;
  productId: string;
  failed: boolean;
  explanation: FailureExplanation | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const [stream, setStream] = useState<'all' | 'frontend' | 'backend'>('all');
  const logs = useSandboxLogs(productId, open, fullStack ? stream : 'all');
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Sandbox logs" description="Build and app output. Secrets are hidden." className="max-w-3xl">
        {failed && (
          <div className="mb-3">
            <ExplanationBox productId={productId} explanation={explanation} />
          </div>
        )}
        {fullStack && (
          <SegmentedControl
            className="mb-3"
            ariaLabel="Which logs"
            value={stream}
            onChange={setStream}
            options={[
              { value: 'all', label: 'All' },
              { value: 'frontend', label: 'Frontend' },
              { value: 'backend', label: 'Backend' },
            ]}
          />
        )}
        {logs.isPending ? (
          <Skeleton className="h-64 w-full" />
        ) : logs.isError ? (
          <ErrorState error={logs.error} compact onRetry={() => void logs.refetch()} />
        ) : (
          <>
            {/* App output is shown as plain text only. */}
            <pre className="max-h-[60vh] overflow-auto whitespace-pre-wrap break-words rounded bg-muted/40 p-3 font-mono text-[11px]">
              {logs.data || 'No logs yet.'}
            </pre>
            <div className="mt-3 flex justify-end">
              <Button variant="outline" size="sm" onClick={() => void logs.refetch()} disabled={logs.isFetching}>
                <RotateCw /> Refresh
              </Button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
