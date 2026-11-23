import type { ReactNode } from 'react';
import { ArrowLeft, ArrowRight, CheckCircle2, CircleDashed, Loader2, X, XCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { RUN_STATUS_META, RunStatusBadge, SeverityBadge } from '@/components/ui/status';
import { useNow } from '@/lib/hooks';
import { cn, durationBetween, formatClock, formatDuration } from '@/lib/utils';
import { KIND_VISUALS } from '../components/nodeVisuals';
import { ROLE_META, getModelLabel } from '../workflow/catalog';
import { KIND_LABELS } from '../workflow/rules';
import type { ExecutionState, ToolCall } from './reducer';

interface ExecutionInspectorProps {
  state: ExecutionState;
  nodeId: string | null;
  onSelect: (nodeId: string | null) => void;
}

export function ExecutionInspector({ state, nodeId, onSelect }: ExecutionInspectorProps) {
  const node = state.graph?.nodes.find((n) => n.id === nodeId);
  if (!node) return <NodeList state={state} onSelect={onSelect} />;
  return <NodeActivity state={state} nodeId={node.id} onClose={() => onSelect(null)} />;
}

function NodeList({ state, onSelect }: { state: ExecutionState; onSelect: (id: string) => void }) {
  return (
    <>
      <header className="border-b px-4 py-3">
        <h2 className="text-sm font-semibold">Execution steps</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Select a step to inspect its activity.</p>
      </header>
      <ul className="flex-1 divide-y overflow-y-auto">
        {state.graph?.nodes.map((n) => {
          const visual = KIND_VISUALS[n.kind];
          const Icon = visual.icon;
          return (
            <li key={n.id}>
              <button type="button" onClick={() => onSelect(n.id)} className="flex w-full items-center gap-2.5 px-4 py-2.5 text-left hover:bg-muted/50">
                <span className={cn('flex h-7 w-7 shrink-0 items-center justify-center rounded-md', visual.iconClass)}>
                  <Icon className="h-3.5 w-3.5" aria-hidden />
                </span>
                <span className="min-w-0 flex-1 truncate text-sm font-medium">{n.label}</span>
                <RunStatusBadge status={state.nodes[n.id]?.status ?? 'pending'} />
              </button>
            </li>
          );
        })}
      </ul>
    </>
  );
}

function NodeActivity({ state, nodeId, onClose }: { state: ExecutionState; nodeId: string; onClose: () => void }) {
  const node = state.graph?.nodes.find((n) => n.id === nodeId);
  const runtime = state.nodes[nodeId];
  const active = runtime?.status === 'running' || runtime?.status === 'planning';
  const now = useNow(1000, active);
  if (!node) return null;

  const labelOf = (id: string) => state.graph?.nodes.find((n) => n.id === id)?.label ?? id;
  const visual = KIND_VISUALS[node.kind];
  const Icon = visual.icon;
  const calls = state.toolCallOrder.map((id) => state.toolCalls[id]).filter((c): c is ToolCall => !!c && c.nodeId === nodeId);
  const incoming = state.handoffs.filter((h) => h.toNodeId === nodeId);
  const outgoing = state.handoffs.filter((h) => h.fromNodeId === nodeId);
  const logs = state.events.filter((e) => e.type === 'log' && e.nodeId === nodeId).slice(-20);
  const findings = state.findings.filter((f) => f.nodeId === nodeId);
  const history = state.events.filter(
    (e): e is Extract<typeof e, { type: 'node.status' }> => e.type === 'node.status' && e.nodeId === nodeId,
  );
  const details = node.details;
  const finishedCalls = calls.filter((c) => c.finishedAt);
  const toolLatencyMs = finishedCalls.reduce((sum, c) => sum + (Date.parse(c.finishedAt as string) - Date.parse(c.startedAt)), 0);

  return (
    <>
      <header className="flex items-center gap-2.5 border-b px-4 py-3">
        <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-md', visual.iconClass)}>
          <Icon className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
            {node.role ? ROLE_META[node.role].label : KIND_LABELS[node.kind]}
          </div>
          <div className="truncate text-sm font-semibold">{node.label}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Back to all steps">
          <X />
        </Button>
      </header>

      <div className="flex-1 space-y-5 overflow-y-auto p-4 text-sm">
        <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-2 text-xs">
          <dt className="text-muted-foreground">Status</dt>
          <dd>
            <RunStatusBadge status={runtime?.status ?? 'pending'} />
          </dd>
          <dt className="text-muted-foreground">Started</dt>
          <dd className="font-mono">{runtime?.startedAt ? formatClock(runtime.startedAt) : '—'}</dd>
          <dt className="text-muted-foreground">Duration</dt>
          <dd className="font-mono">{durationBetween(runtime?.startedAt, runtime?.finishedAt, now)}</dd>
          <dt className="text-muted-foreground">Attempts</dt>
          <dd>{runtime?.attempts || '—'}</dd>
          <dt className="text-muted-foreground">Tokens</dt>
          <dd>
            {runtime?.tokens
              ? `${runtime.tokens.input.toLocaleString()} in · ${runtime.tokens.output.toLocaleString()} out`
              : <span className="text-muted-foreground">Not reported</span>}
          </dd>
          <dt className="text-muted-foreground">Tool latency</dt>
          <dd className="font-mono">
            {finishedCalls.length ? (
              `${formatDuration(toolLatencyMs)} across ${finishedCalls.length} call${finishedCalls.length === 1 ? '' : 's'}`
            ) : (
              <span className="font-sans text-muted-foreground">No completed calls</span>
            )}
          </dd>
        </dl>

        {runtime?.lastMessage && (
          <p className="rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground">{runtime.lastMessage}</p>
        )}

        <Block title="Assignment">
          <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5 text-xs">
            <dt className="text-muted-foreground">Objective</dt>
            <dd>{details?.objective ?? <NotReported />}</dd>
            <dt className="text-muted-foreground">Product</dt>
            <dd>{details?.productName ?? <NotReported />}</dd>
          </dl>
        </Block>

        {node.kind === 'agent' && (
          <Block title="Model & configuration">
            <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5 text-xs">
              <dt className="text-muted-foreground">Model</dt>
              <dd>{details?.modelId ? getModelLabel(details.modelId) : <NotReported />}</dd>
              <dt className="text-muted-foreground">Temperature</dt>
              <dd className="font-mono">{details?.temperature ?? <NotReported />}</dd>
              <dt className="text-muted-foreground">Max output</dt>
              <dd className="font-mono">{details?.maxOutputTokens ? `${details.maxOutputTokens.toLocaleString()} tokens` : <NotReported />}</dd>
              <dt className="text-muted-foreground">Tools</dt>
              <dd>
                <ChipList items={details?.tools} />
              </dd>
              <dt className="text-muted-foreground">MCP</dt>
              <dd>
                <ChipList items={details?.mcpServers} emptyText="No MCP connections" />
              </dd>
            </dl>
          </Block>
        )}

        {runtime && runtime.errors.length > 0 && (
          <Block title="Errors">
            <ul className="space-y-1.5">
              {runtime.errors.map((err, i) => (
                <li key={i} className="rounded-md border border-danger/30 bg-danger/5 px-2.5 py-1.5 font-mono text-[11px] text-danger">
                  {err}
                </li>
              ))}
            </ul>
          </Block>
        )}

        <Block title="Input (handoffs received)" empty="No handoff received yet.">
          {incoming.length > 0 && (
            <ul className="space-y-1.5">
              {incoming.map((h) => (
                <li key={h.id} className="rounded-md border px-2.5 py-1.5 text-xs">
                  <div className="flex items-center gap-1 font-medium">
                    <ArrowLeft className="h-3 w-3 text-muted-foreground" aria-hidden /> from {labelOf(h.fromNodeId)}
                    <span className="ml-auto font-mono text-[10px] text-muted-foreground">{formatClock(h.ts)}</span>
                  </div>
                  {h.summary && <p className="mt-0.5 text-muted-foreground">{h.summary}</p>}
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Tool calls" empty="No tool calls reported.">
          {calls.length > 0 && (
            <ul className="space-y-1.5">
              {calls.map((call) => (
                <ToolCallItem key={call.callId} call={call} now={now} />
              ))}
            </ul>
          )}
        </Block>

        <Block title="Output (handoffs sent)" empty="No handoff sent yet.">
          {outgoing.length > 0 && (
            <ul className="space-y-1.5">
              {outgoing.map((h) => (
                <li key={h.id} className="rounded-md border px-2.5 py-1.5 text-xs">
                  <div className="flex items-center gap-1 font-medium">
                    <ArrowRight className="h-3 w-3 text-muted-foreground" aria-hidden /> to {labelOf(h.toNodeId)}
                    <span className="ml-auto font-mono text-[10px] text-muted-foreground">{formatClock(h.ts)}</span>
                  </div>
                  {h.summary && <p className="mt-0.5 text-muted-foreground">{h.summary}</p>}
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Findings produced" empty="No findings reported by this step.">
          {findings.length > 0 && (
            <ul className="space-y-1.5">
              {findings.map((f) => (
                <li key={f.findingId} className="flex items-start gap-2 rounded-md border px-2.5 py-1.5 text-xs">
                  <SeverityBadge severity={f.severity} />
                  <span className="min-w-0 flex-1">{f.title}</span>
                </li>
              ))}
            </ul>
          )}
        </Block>

        <Block title="Execution history" empty="No state changes reported yet.">
          {history.length > 0 && (
            <ol className="space-y-1 text-xs">
              {history.map((e) => (
                <li key={e.id} className="flex items-start gap-2">
                  <span className="w-16 shrink-0 font-mono text-[11px] text-muted-foreground">{formatClock(e.ts)}</span>
                  <span className="min-w-0 flex-1">
                    <span className="font-medium">{RUN_STATUS_META[e.status].label}</span>
                    {e.attempt && e.attempt > 1 ? <span className="text-warning"> · attempt {e.attempt}</span> : null}
                    {e.message && <span className="block text-muted-foreground">{e.message}</span>}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Block>

        <Block title="Recent logs" empty="No logs for this step.">
          {logs.length > 0 && (
            <ul className="space-y-1 font-mono text-[11px]">
              {logs.map((e) =>
                e.type === 'log' ? (
                  <li key={e.id} className={cn(e.level === 'error' && 'text-danger', e.level === 'warn' && 'text-warning')}>
                    <span className="text-muted-foreground">{formatClock(e.ts)}</span> {e.message}
                  </li>
                ) : null,
              )}
            </ul>
          )}
        </Block>
      </div>
    </>
  );
}

function NotReported() {
  return <span className="text-muted-foreground">Not reported</span>;
}

function ChipList({ items, emptyText = 'None reported' }: { items?: string[]; emptyText?: string }) {
  if (!items) return <NotReported />;
  if (items.length === 0) return <span className="text-muted-foreground">{emptyText}</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {items.map((item) => (
        <code key={item} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
          {item}
        </code>
      ))}
    </span>
  );
}

function Block({ title, empty, children }: { title: string; empty?: string; children: ReactNode }) {
  const hasContent = children !== false && children !== null && children !== undefined;
  return (
    <section>
      <h3 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{title}</h3>
      {hasContent ? children : <p className="text-xs text-muted-foreground">{empty}</p>}
    </section>
  );
}

function ToolCallItem({ call, now }: { call: ToolCall; now: number }) {
  const Icon = call.outcome === 'running' ? Loader2 : call.outcome === 'succeeded' ? CheckCircle2 : call.outcome === 'failed' ? XCircle : CircleDashed;
  return (
    <li className="rounded-md border text-xs">
      <details>
        <summary className="flex cursor-pointer list-none items-center gap-2 px-2.5 py-1.5">
          <Icon
            className={cn(
              'h-3.5 w-3.5 shrink-0',
              call.outcome === 'running' && 'animate-spin text-primary',
              call.outcome === 'succeeded' && 'text-success',
              call.outcome === 'failed' && 'text-danger',
            )}
            aria-label={call.outcome}
          />
          <span className="font-mono font-medium">{call.toolName}</span>
          <span className="ml-auto font-mono text-[10px] text-muted-foreground">{durationBetween(call.startedAt, call.finishedAt, now)}</span>
        </summary>
        <div className="space-y-2 border-t px-2.5 py-2">
          {/* Rendered as plain text — tool output is never interpreted as HTML. */}
          <IO label="Input" value={call.input} />
          <IO label={call.outcome === 'failed' ? 'Error' : 'Output'} value={call.outcome === 'failed' ? call.error : call.output} />
        </div>
      </details>
    </li>
  );
}

function IO({ label, value }: { label: string; value?: string }) {
  return (
    <div>
      <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">{label}</div>
      {value ? (
        <pre className="mt-0.5 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded bg-muted/60 p-2 font-mono text-[11px]">{value}</pre>
      ) : (
        <p className="mt-0.5 text-muted-foreground">Not reported</p>
      )}
    </div>
  );
}
