import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ReactFlowProvider } from '@xyflow/react';
import { FlaskConical, Loader2, Radio, Unplug } from 'lucide-react';
import { useAssessments } from '@/api/queries';
import { env } from '@/config/env';
import { Button } from '@/components/ui/button';
import { DataSourceBadge, EmptyState, Notice } from '@/components/ui/feedback';
import { Select } from '@/components/ui/form';
import { RUN_STATUS_META } from '@/components/ui/status';
import { Tooltip } from '@/components/ui/tooltip';
import { ACTIVE_RUN_STATUSES } from '@/types/domain';
import { cn } from '@/lib/utils';
import { ExecutionActivity } from './ExecutionActivity';
import { ExecutionGraph } from './ExecutionGraph';
import { ExecutionInspector } from './ExecutionInspector';
import { ExecutionSummary } from './ExecutionSummary';
import { useExecutionStream, type ConnectionState, type StreamSource } from './useExecutionStream';

export function LiveExecutionView() {
  const [params, setParams] = useSearchParams();
  const requested = params.get('assessment');
  const assessments = useAssessments();
  const liveAssessments =
    assessments.data?.source === 'live'
      ? [...assessments.data.data].sort((a, b) => Number(ACTIVE_RUN_STATUSES.has(b.status)) - Number(ACTIVE_RUN_STATUSES.has(a.status)))
      : [];

  const [source, setSource] = useState<StreamSource>(() =>
    requested && env.apiBaseUrl ? { kind: 'live', assessmentId: requested } : null,
  );
  const [picker, setPicker] = useState(requested ?? '');
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const { state, connection, error } = useExecutionStream(source);

  useEffect(() => setSelectedNodeId(null), [source]);

  const follow = () => {
    if (!picker) return;
    setSource({ kind: 'live', assessmentId: picker });
    setParams(
      (p) => {
        p.set('mode', 'live');
        p.set('assessment', picker);
        return p;
      },
      { replace: true },
    );
  };

  const disconnect = () => {
    setSource(null);
    setParams(
      (p) => {
        p.delete('assessment');
        return p;
      },
      { replace: true },
    );
  };

  const simulated = source?.kind === 'simulated';

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b bg-card px-4 py-2">
        <Radio className="h-4 w-4 text-muted-foreground" aria-hidden />
        <span className="text-xs font-medium text-muted-foreground">Execution source</span>
        {env.apiBaseUrl ? (
          <>
            <Select
              aria-label="Assessment to follow"
              value={picker}
              onChange={(e) => setPicker(e.target.value)}
              className="h-8 w-auto min-w-[260px] text-xs"
            >
              <option value="">{assessments.isPending ? 'Loading assessments…' : 'Select an assessment…'}</option>
              {picker && !liveAssessments.some((a) => a.id === picker) && <option value={picker}>{picker}</option>}
              {liveAssessments.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.id} · {a.productName} · {RUN_STATUS_META[a.status].label}
                </option>
              ))}
            </Select>
            <Button
              size="sm"
              onClick={follow}
              disabled={!picker || (source?.kind === 'live' && source.assessmentId === picker)}
            >
              Follow
            </Button>
          </>
        ) : (
          <span className="text-xs text-muted-foreground">Backend not connected</span>
        )}
        {env.sampleDataEnabled && !env.apiBaseUrl && (
          <Tooltip content="Plays a scripted event sequence for UI development. Nothing actually runs.">
            <Button variant="outline" size="sm" onClick={() => setSource({ kind: 'simulated', runId: Date.now() })}>
              <FlaskConical />
              {simulated ? 'Restart simulation' : 'Run simulated demo'}
            </Button>
          </Tooltip>
        )}
        {source && (
          <Button variant="ghost" size="sm" onClick={disconnect}>
            <Unplug /> Disconnect
          </Button>
        )}
        <div className="ml-auto flex items-center gap-2">
          {simulated && <DataSourceBadge source="simulated" />}
          <ConnectionPill connection={connection} />
        </div>
      </div>

      {simulated && (
        <Notice tone="warning" title="Simulated execution — not real agent activity" className="mx-4 mt-3">
          This run is a scripted development simulation. No agents, models or tools ran, and it reflects no real product.
        </Notice>
      )}

      {!source ? (
        <EmptyState
          className="flex-1"
          icon={Radio}
          title={env.apiBaseUrl ? 'No execution selected' : 'Live execution needs the AgnoGuard event stream'}
          description={
            env.apiBaseUrl ? (
              'Choose an assessment to follow its agents, handoffs and tool calls as the orchestrator reports them. Nothing here is generated by the browser.'
            ) : (
              <>
                Connect a backend that streams assessment events (<code className="font-mono text-xs">GET /assessments/:id/events</code>, Server-Sent
                Events). See <code className="font-mono text-xs">docs/api-contract.md</code>.
                {env.sampleDataEnabled && ' Meanwhile you can run a clearly labelled simulation.'}
              </>
            )
          }
        />
      ) : !state.graph ? (
        error ? (
          <EmptyState className="flex-1" icon={Unplug} title="Unable to follow this execution" description={error} />
        ) : (
          <EmptyState
            className="flex-1"
            icon={Loader2}
            title={connection === 'open' ? 'Connected — waiting for the execution plan' : 'Connecting to the event stream…'}
            description="The graph appears when the orchestrator publishes the execution.started event for this assessment."
          />
        )
      ) : (
        <ReactFlowProvider>
          <ExecutionSummary state={state} />
          {error && (
            <Notice tone="danger" title="Event stream interrupted" className="mx-4 mt-3">
              {error} The view below shows the last events received.
            </Notice>
          )}
          <div className="relative flex min-h-0 flex-1">
            <div className="flex min-w-0 flex-1 flex-col">
              <div className="relative min-h-[240px] flex-[3]">
                <ExecutionGraph state={state} selectedNodeId={selectedNodeId} onSelect={setSelectedNodeId} />
              </div>
              <div className="min-h-[160px] flex-[2] border-t">
                <ExecutionActivity state={state} selectedNodeId={selectedNodeId} onSelect={setSelectedNodeId} />
              </div>
            </div>
            <aside
              aria-label="Execution inspector"
              className={cn(
                'flex w-[340px] max-w-full flex-col border-l bg-card',
                selectedNodeId ? 'absolute inset-y-0 right-0 z-20 shadow-pop lg:static lg:shadow-none' : 'hidden lg:flex',
              )}
            >
              <ExecutionInspector state={state} nodeId={selectedNodeId} onSelect={setSelectedNodeId} />
            </aside>
          </div>
        </ReactFlowProvider>
      )}
    </div>
  );
}

function ConnectionPill({ connection }: { connection: ConnectionState }) {
  const meta: Record<ConnectionState, { label: string; dot: string }> = {
    idle: { label: 'Not connected', dot: 'bg-muted-foreground/50' },
    connecting: { label: 'Connecting', dot: 'bg-info animate-pulse' },
    open: { label: 'Streaming', dot: 'bg-success' },
    reconnecting: { label: 'Reconnecting', dot: 'bg-warning animate-pulse' },
    closed: { label: 'Stream ended', dot: 'bg-muted-foreground' },
    error: { label: 'Stream error', dot: 'bg-danger' },
  };
  const m = meta[connection];
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium text-muted-foreground" role="status">
      <span className={cn('h-1.5 w-1.5 rounded-full', m.dot)} aria-hidden />
      {m.label}
    </span>
  );
}
