import { useState } from 'react';
import { Box, FileText, Loader2, Lock, Play, RotateCw, Square } from 'lucide-react';
import { useSandboxLogs, useStartSandbox, useStopSandbox } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import type { Product, ProductSandbox } from '@/types/domain';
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
export function SandboxCard({ product }: { product: Product }) {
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

        {(start.isError || stop.isError) && <Notice tone="danger" title={describeError(start.error ?? stop.error).message} />}

        <div className="flex flex-wrap gap-2">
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
          {hasLogs && (
            <Button variant="ghost" size="sm" onClick={() => setShowLogs(true)}>
              <FileText /> Logs
            </Button>
          )}
        </div>
      </div>
      <LogsDialog productId={product.id} open={showLogs} onOpenChange={setShowLogs} />
    </Card>
  );
}

function LogsDialog({ productId, open, onOpenChange }: { productId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const logs = useSandboxLogs(productId, open);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Sandbox logs" description="Build and app output. Secrets are hidden." className="max-w-3xl">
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
