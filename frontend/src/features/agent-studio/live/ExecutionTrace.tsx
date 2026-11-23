import { useMemo } from 'react';
import { Wrench } from 'lucide-react';
import { useNow } from '@/lib/hooks';
import { cn, formatDuration } from '@/lib/utils';
import { KIND_VISUALS } from '../components/nodeVisuals';
import type { ExecutionState } from './reducer';
import { buildTrace, type TraceSpan } from './trace';

const BAR_COLOR: Record<string, string> = {
  running: 'bg-primary',
  planning: 'bg-info',
  awaiting_approval: 'bg-warning',
  completed: 'bg-success',
  succeeded: 'bg-success',
  failed: 'bg-danger',
  inconclusive: 'bg-warning',
  cancelled: 'bg-muted-foreground',
  pending: 'bg-muted-foreground/50',
};

interface ExecutionTraceProps {
  state: ExecutionState;
  selectedNodeId: string | null;
  onSelect: (nodeId: string) => void;
}

/** Waterfall of reported spans: steps nested under the step that handed off to them, tool calls under their step. */
export function ExecutionTrace({ state, selectedNodeId, onSelect }: ExecutionTraceProps) {
  const running = !!state.startedAt && !state.finishedAt;
  const now = useNow(1000, running);
  const spans = useMemo(() => buildTrace(state), [state]);

  if (spans.length === 0) return <p className="p-4 text-xs text-muted-foreground">No steps have started yet.</p>;

  const t0 = Math.min(...spans.map((s) => s.start));
  const tEnd = Math.max(state.finishedAt ? Date.parse(state.finishedAt) : now, ...spans.map((s) => s.end ?? now));
  const total = Math.max(tEnd - t0, 1);

  return (
    <div className="h-full overflow-y-auto">
      <div className="sticky top-0 z-10 grid grid-cols-[minmax(180px,34%)_1fr_64px] border-b bg-card px-4 py-1 text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
        <span>Span</span>
        <span>Timeline · {formatDuration(total)}</span>
        <span className="text-right">Duration</span>
      </div>
      <ul>
        {spans.map((span) => (
          <SpanRow
            key={span.id}
            span={span}
            t0={t0}
            total={total}
            now={now}
            selected={span.nodeId === selectedNodeId}
            onSelect={() => onSelect(span.nodeId)}
          />
        ))}
      </ul>
    </div>
  );
}

function SpanRow({
  span,
  t0,
  total,
  now,
  selected,
  onSelect,
}: {
  span: TraceSpan;
  t0: number;
  total: number;
  now: number;
  selected: boolean;
  onSelect: () => void;
}) {
  const end = span.end ?? now;
  const left = ((span.start - t0) / total) * 100;
  const width = Math.max(((end - span.start) / total) * 100, 0.6);
  const Icon = span.type === 'tool' ? Wrench : KIND_VISUALS[span.kind].icon;

  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        className={cn(
          'grid w-full grid-cols-[minmax(180px,34%)_1fr_64px] items-center px-4 py-1 text-left text-xs hover:bg-muted/50',
          selected && 'bg-primary/5',
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5" style={{ paddingLeft: span.depth * 14 }}>
          <Icon className={cn('h-3 w-3 shrink-0', span.type === 'tool' ? 'text-info' : 'text-muted-foreground')} aria-hidden />
          <span className={cn('truncate', span.type === 'tool' ? 'font-mono text-[11px]' : 'font-medium')}>{span.label}</span>
        </span>
        <span className="relative h-3 rounded-sm bg-muted/50" aria-hidden>
          <span
            className={cn('absolute inset-y-0 rounded-sm', BAR_COLOR[span.status] ?? 'bg-muted-foreground', span.end === null && 'animate-pulse')}
            style={{ left: `${left}%`, width: `${Math.min(width, 100 - left)}%` }}
          />
        </span>
        <span className="text-right font-mono text-[11px] tabular-nums text-muted-foreground">
          {formatDuration(end - span.start)}
          <span className="sr-only"> {span.status}</span>
        </span>
      </button>
    </li>
  );
}
