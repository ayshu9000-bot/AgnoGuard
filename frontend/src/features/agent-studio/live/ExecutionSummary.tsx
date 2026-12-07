import { AlertTriangle } from 'lucide-react';
import { RunStatusBadge, VerdictBadge } from '@/components/ui/status';
import { Tooltip } from '@/components/ui/tooltip';
import { useNow } from '@/lib/hooks';
import { durationBetween } from '@/lib/utils';
import type { ExecutionState } from './reducer';

export function ExecutionSummary({ state }: { state: ExecutionState }) {
  const running = !!state.startedAt && !state.finishedAt;
  const now = useNow(1000, running);
  const runtimes = Object.values(state.nodes);
  const completed = runtimes.filter((r) => r.status === 'completed').length;
  const failedNodes = runtimes.filter((r) => r.status === 'failed').length;
  const calls = Object.values(state.toolCalls);
  const activeCalls = calls.filter((c) => c.outcome === 'running').length;
  const failedCalls = calls.filter((c) => c.outcome === 'failed').length;
  const tokens = runtimes.reduce(
    (acc, r) => (r.tokens ? { input: acc.input + r.tokens.input, output: acc.output + r.tokens.output, reported: true } : acc),
    { input: 0, output: 0, reported: false },
  );

  const items: Array<{ label: string; value: string; tip?: string }> = [
    { label: 'Duration', value: durationBetween(state.startedAt, state.finishedAt, now) },
    { label: 'Steps completed', value: `${completed} / ${runtimes.length}${failedNodes ? ` · ${failedNodes} failed` : ''}` },
    { label: 'Tool calls', value: `${calls.length}${activeCalls ? ` · ${activeCalls} active` : ''}${failedCalls ? ` · ${failedCalls} failed` : ''}` },
    { label: 'Handoffs', value: String(state.handoffs.length) },
    {
      label: 'Tokens',
      value: tokens.reported ? `${(tokens.input + tokens.output).toLocaleString()}` : 'Not reported',
      tip: tokens.reported ? `${tokens.input.toLocaleString()} input · ${tokens.output.toLocaleString()} output` : 'The orchestrator has not reported token usage.',
    },
  ];

  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b bg-card px-4 py-2.5">
      <div className="flex items-center gap-2">
        <span className="font-mono text-xs text-muted-foreground">{state.assessmentId}</span>
        {state.status && <RunStatusBadge status={state.status} />}
        <VerdictBadge verdict={state.verdict} />
      </div>
      <dl className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs">
        {items.map((item) => {
          const body = (
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted-foreground">{item.label}</dt>
              <dd className="font-medium tabular-nums">{item.value}</dd>
            </div>
          );
          return item.tip ? (
            <Tooltip key={item.label} content={item.tip}>
              {body}
            </Tooltip>
          ) : (
            <div key={item.label}>{body}</div>
          );
        })}
      </dl>
      {state.rejectedEvents > 0 && (
        <Tooltip content="These events did not match the expected schema and were ignored. Check backend/frontend contract versions.">
          <span className="ml-auto inline-flex items-center gap-1 text-xs text-warning">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
            {state.rejectedEvents} malformed event{state.rejectedEvents === 1 ? '' : 's'} ignored
          </span>
        </Tooltip>
      )}
      {state.statusMessage && <p className="w-full text-xs text-muted-foreground">{state.statusMessage}</p>}
    </div>
  );
}
