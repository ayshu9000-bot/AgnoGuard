import { useEffect, useMemo, useRef, useState } from 'react';
import { cn, formatClock } from '@/lib/utils';
import { describeEvent, type EventTone } from './describe';
import type { LogLevel } from './events';
import { ExecutionTrace } from './ExecutionTrace';
import type { ExecutionState } from './reducer';

const TONE_DOT: Record<EventTone, string> = {
  neutral: 'bg-muted-foreground/50',
  info: 'bg-info',
  success: 'bg-success',
  warning: 'bg-warning',
  danger: 'bg-danger',
};

const LEVELS: LogLevel[] = ['debug', 'info', 'warn', 'error'];

interface ExecutionActivityProps {
  state: ExecutionState;
  selectedNodeId: string | null;
  onSelect: (nodeId: string) => void;
}

/** Bottom panel: timeline, parent-child trace and raw logs — all from backend events only. */
export function ExecutionActivity({ state, selectedNodeId, onSelect }: ExecutionActivityProps) {
  const [tab, setTab] = useState<'timeline' | 'trace' | 'logs'>('timeline');
  const logCount = state.events.filter((e) => e.type === 'log').length;

  return (
    <div className="flex h-full flex-col bg-card">
      <div role="tablist" aria-label="Execution activity" className="flex items-center gap-1 border-b px-3">
        {(['timeline', 'trace', 'logs'] as const).map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={cn(
              '-mb-px border-b-2 px-3 py-2 text-xs font-medium capitalize transition-colors',
              tab === t ? 'border-primary text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {t}
            {t === 'logs' && <span className="ml-1 tabular-nums text-muted-foreground">({logCount})</span>}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1">
        {tab === 'timeline' ? (
          <Timeline state={state} selectedNodeId={selectedNodeId} onSelect={onSelect} />
        ) : tab === 'trace' ? (
          <ExecutionTrace state={state} selectedNodeId={selectedNodeId} onSelect={onSelect} />
        ) : (
          <Logs state={state} selectedNodeId={selectedNodeId} />
        )}
      </div>
    </div>
  );
}

function useAutoScroll(dependency: unknown) {
  const ref = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  useEffect(() => {
    if (follow && ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [dependency, follow]);
  const onScroll = () => {
    const el = ref.current;
    if (el) setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 24);
  };
  return { ref, onScroll };
}

function Timeline({ state, selectedNodeId, onSelect }: ExecutionActivityProps) {
  const { events, graph } = state;
  const items = useMemo(() => {
    const labelOf = (id: string) => graph?.nodes.find((n) => n.id === id)?.label ?? id;
    return events.flatMap((event) => {
      const described = describeEvent(event, labelOf);
      return described ? [{ event, described }] : [];
    });
  }, [events, graph]);
  const { ref, onScroll } = useAutoScroll(items.length);

  if (items.length === 0) return <p className="p-4 text-xs text-muted-foreground">No events yet.</p>;

  return (
    <div ref={ref} onScroll={onScroll} className="h-full overflow-y-auto">
      <ol className="py-1">
        {items.map(({ event, described }) => {
          const clickable = !!described.nodeId;
          return (
            <li key={event.id}>
              <button
                type="button"
                disabled={!clickable}
                onClick={() => described.nodeId && onSelect(described.nodeId)}
                className={cn(
                  'flex w-full items-start gap-3 px-4 py-1.5 text-left text-xs',
                  clickable && 'hover:bg-muted/50',
                  described.nodeId && described.nodeId === selectedNodeId && 'bg-primary/5',
                )}
              >
                <span className="w-16 shrink-0 font-mono text-[11px] text-muted-foreground">{formatClock(event.ts)}</span>
                <span className={cn('mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full', TONE_DOT[described.tone])} aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{described.title}</span>
                  {described.detail && <span className="block truncate text-muted-foreground">{described.detail}</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function Logs({ state, selectedNodeId }: { state: ExecutionState; selectedNodeId: string | null }) {
  const [minLevel, setMinLevel] = useState<LogLevel>('info');
  const [onlySelected, setOnlySelected] = useState(false);
  const labelOf = (id: string) => state.graph?.nodes.find((n) => n.id === id)?.label ?? id;

  const logs = state.events.filter(
    (e): e is Extract<typeof e, { type: 'log' }> =>
      e.type === 'log' &&
      LEVELS.indexOf(e.level) >= LEVELS.indexOf(minLevel) &&
      (!onlySelected || !selectedNodeId || e.nodeId === selectedNodeId),
  );
  const { ref, onScroll } = useAutoScroll(logs.length);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-3 border-b px-4 py-1.5 text-xs">
        <label className="flex items-center gap-1.5 text-muted-foreground">
          Level
          <select
            value={minLevel}
            onChange={(e) => setMinLevel(e.target.value as LogLevel)}
            className="rounded border bg-card px-1.5 py-0.5 text-xs text-foreground"
          >
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l}+
              </option>
            ))}
          </select>
        </label>
        <label className={cn('flex items-center gap-1.5 text-muted-foreground', !selectedNodeId && 'opacity-50')}>
          <input type="checkbox" checked={onlySelected} disabled={!selectedNodeId} onChange={(e) => setOnlySelected(e.target.checked)} />
          Selected step only
        </label>
      </div>
      <div ref={ref} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto px-4 py-1.5 font-mono text-[11px]">
        {logs.length === 0 ? (
          <p className="py-2 font-sans text-xs text-muted-foreground">No log lines match.</p>
        ) : (
          logs.map((log) => (
            <div key={log.id} className="flex gap-3 py-0.5">
              <span className="shrink-0 text-muted-foreground">{formatClock(log.ts)}</span>
              <span
                className={cn(
                  'w-10 shrink-0 uppercase',
                  log.level === 'error' && 'text-danger',
                  log.level === 'warn' && 'text-warning',
                  log.level === 'info' && 'text-info',
                  log.level === 'debug' && 'text-muted-foreground',
                )}
              >
                {log.level}
              </span>
              {log.nodeId && <span className="shrink-0 text-muted-foreground">[{labelOf(log.nodeId)}]</span>}
              <span className="min-w-0 whitespace-pre-wrap break-words">{log.message}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
