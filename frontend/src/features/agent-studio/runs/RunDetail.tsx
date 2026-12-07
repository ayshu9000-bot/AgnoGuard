import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Loader2, Square, X } from 'lucide-react';
import { useAgentRun, useAgentRunTools, useCancelAgentRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/dialog';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { useNow } from '@/lib/hooks';
import { cn, durationBetween, formatDateTime } from '@/lib/utils';
import type { AgentToolCall } from '@/types/domain';
import { formatMs, isActive, STATUS } from './runs';

const TOOL_TONE: Record<string, BadgeTone> = { success: 'success', error: 'danger', blocked: 'warning', cancelled: 'neutral' };

/** One run, as the backend recorded it: state, times, input, advisory output, error, and every tool call. */
export function RunDetail({ runId, onClose }: { runId: string; onClose: () => void }) {
  const run = useAgentRun(runId);
  const active = run.data ? isActive(run.data.status) : false;
  const tools = useAgentRunTools(runId, active);
  const cancel = useCancelAgentRun();
  const [confirm, setConfirm] = useState(false);
  const now = useNow(1000, active);
  const r = run.data;
  const queryClient = useQueryClient();
  useEffect(() => {
    // A run that changes state is also changed in the history list: refresh it now, not at its next poll.
    if (r) void queryClient.invalidateQueries({ queryKey: ['agent-runs', 'list'] });
  }, [r?.status, queryClient]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <Button variant="ghost" size="icon" className="lg:hidden" onClick={onClose} aria-label="Back to runs">
          <ArrowLeft />
        </Button>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold">{r?.agentName ?? 'Run'}</h2>
          <div className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">{runId}</div>
        </div>
        {r && (
          <Badge tone={STATUS[r.status].tone}>
            {active && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
            {STATUS[r.status].label}
          </Badge>
        )}
        <Button variant="ghost" size="icon" className="hidden lg:inline-flex" onClick={onClose} aria-label="Close details">
          <X />
        </Button>
      </div>

      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        {run.isPending ? (
          <Skeleton className="h-40 w-full" />
        ) : run.isError || !r ? (
          <ErrorState error={run.error} compact onRetry={() => void run.refetch()} />
        ) : (
          <>
            {r.canCancel && (
              <EditOnly>
                <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => setConfirm(true)}>
                  {cancel.isPending ? <Loader2 className="animate-spin" /> : <Square />} Cancel run
                </Button>
              </EditOnly>
            )}
            {cancel.isError && <Notice tone="danger" title={describeError(cancel.error).message} />}

            {r.error && (
              <Notice tone="danger" title={r.errorCode ?? 'Error'}>
                {r.error}
              </Notice>
            )}

            <dl className="grid grid-cols-[88px_1fr] gap-x-3 gap-y-1.5 text-sm">
              <Row label="Product">{r.productName ?? '—'}</Row>
              <Row label="Created">{formatDateTime(r.createdAt)}</Row>
              <Row label="Started">{r.startedAt ? formatDateTime(r.startedAt) : '—'}</Row>
              <Row label="Finished">{r.finishedAt ? formatDateTime(r.finishedAt) : '—'}</Row>
              <Row label="Duration">{active && r.startedAt ? durationBetween(r.startedAt, null, now) : active ? 'Waiting' : formatMs(r.durationMs)}</Row>
              {r.model && <Row label="Model">{[r.provider, r.model].filter(Boolean).join(' · ')}</Row>}
              {(r.promptTokens > 0 || r.completionTokens > 0) && <Row label="Tokens">{`${r.promptTokens} in · ${r.completionTokens} out`}</Row>}
              {r.statusDetail && <Row label="Detail">{r.statusDetail}</Row>}
            </dl>

            {r.summary && <Section title="Summary">{r.summary}</Section>}

            {r.output && (
              <Section title="Output · advisory">
                <Pre value={r.output} />
              </Section>
            )}

            <details className="text-sm">
              <summary className="cursor-pointer text-[11px] font-medium uppercase tracking-wider text-muted-foreground">Input</summary>
              <div className="mt-2">
                <Pre value={r.input} />
              </div>
            </details>

            <Section title={`Tool calls${tools.data ? ` · ${tools.data.length}` : ''}`}>
              {tools.isPending ? (
                <Skeleton className="h-10 w-full" />
              ) : tools.isError ? (
                <ErrorState error={tools.error} compact onRetry={() => void tools.refetch()} />
              ) : tools.data.length === 0 ? (
                <p className="text-muted-foreground">{active ? 'None yet.' : 'None.'}</p>
              ) : (
                <ul className="divide-y rounded-md border">
                  {tools.data.map((c) => (
                    <ToolCall key={c.id} call={c} />
                  ))}
                </ul>
              )}
            </Section>
          </>
        )}
      </div>

      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Cancel this run?"
        description="It stops at its next step. Nothing it was still working on is saved."
        confirmLabel="Cancel run"
        onConfirm={() => cancel.mutate(runId)}
      />
    </div>
  );
}

function ToolCall({ call: c }: { call: AgentToolCall }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/40">
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{c.toolName}</span>
        <Badge tone={TOOL_TONE[c.status] ?? 'neutral'}>{c.status}</Badge>
        <span className="w-14 text-right font-mono text-[11px] tabular-nums text-muted-foreground">{formatMs(c.durationMs)}</span>
      </button>
      {open && (
        <div className="space-y-2 border-t bg-muted/20 p-3">
          {c.error && <Notice tone="danger" title={c.error} />}
          <Labeled label="Arguments">
            <Pre value={c.arguments} />
          </Labeled>
          {c.output && Object.keys(c.output).length > 0 && (
            <Labeled label="Result">
              <Pre value={c.output} />
            </Labeled>
          )}
        </div>
      )}
    </li>
  );
}

const Row = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <>
    <dt className="text-xs text-muted-foreground">{label}</dt>
    <dd className="min-w-0 break-words">{children}</dd>
  </>
);

const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <section className="space-y-1.5 text-sm">
    <h3 className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{title}</h3>
    {children}
  </section>
);

const Labeled = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div>
    <div className="mb-0.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{label}</div>
    {children}
  </div>
);

/** Plain text only: agent and tool output is never rendered as HTML. */
function Pre({ value }: { value: unknown }) {
  return <pre className={cn('max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-muted/40 p-2 font-mono text-[11px]')}>{JSON.stringify(value, null, 2)}</pre>;
}
