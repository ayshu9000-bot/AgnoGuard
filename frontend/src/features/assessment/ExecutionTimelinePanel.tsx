import { useEffect, useMemo, useState } from 'react';
import { Empty, Tag } from 'antd';
import { CheckCircle2, Loader2, ShieldAlert, XCircle } from 'lucide-react';
import { endpoints } from '@/api/endpoints';
import { apiRequest } from '@/api/client';
import type { ExecutionEventItem } from '@/types/autonomous';
import { formatDuration } from '@/lib/utils';
import { currentWaitingStep, plainSteps, type StepTone } from './eventText';

const TONE_DOT: Record<StepTone, string> = { done: 'bg-emerald-500', waiting: 'bg-amber-500', problem: 'bg-rose-500', info: 'bg-slate-400' };

interface LiveTestItem {
  id: string;
  runId: string;
  tool: string;
  capability: string;
  name: string;
  status: string;
  severity: string;
  description: string | null;
  error: string | null;
  durationMs: number | null;
  createdAt: string | null;
}

interface ToolLogsSummary {
  passed: number;
  running: number;
  failed: number;
  blocked: number;
  total: number;
}

type FilterKey = 'all' | 'running' | 'passed' | 'failed' | 'blocked';

const STATUS_TAG: Record<string, string> = {
  passed: 'success',
  completed: 'success',
  running: 'processing',
  queued: 'processing',
  failed: 'error',
  error: 'error',
  blocked: 'warning',
  skipped: 'default',
  planned: 'default',
  selected: 'default',
};

function normalizeStatus(status: string): FilterKey {
  const s = status.toLowerCase();
  if (s === 'running' || s === 'queued' || s === 'in_progress') return 'running';
  if (s === 'passed' || s === 'completed' || s === 'ok') return 'passed';
  if (s === 'failed' || s === 'error') return 'failed';
  if (s === 'blocked' || s === 'skipped') return 'blocked';
  return 'all';
}

export function ExecutionTimelinePanel({
  assessmentId,
  events,
}: {
  assessmentId: string;
  events: ExecutionEventItem[];
}) {
  const [tests, setTests] = useState<LiveTestItem[]>([]);
  const [summary, setSummary] = useState<ToolLogsSummary>({ passed: 0, running: 0, failed: 0, blocked: 0, total: 0 });
  const [filter, setFilter] = useState<FilterKey>('all');
  const [agentFilter, setAgentFilter] = useState<string>('all');

  useEffect(() => {
    let active = true;
    apiRequest<{ tests?: LiveTestItem[]; summary?: ToolLogsSummary }>(endpoints.assessmentToolLogs(assessmentId))
      .then((res) => {
        if (!active) return;
        setTests(res.tests ?? []);
        if (res.summary) setSummary(res.summary);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [assessmentId, events.length]);

  // The run in plain words, in order (setup collapsed, duplicates dropped).
  const steps = useMemo(() => plainSteps(events), [events]);

  const agentsInRun = useMemo(() => {
    const counts = new Map<string, number>();
    for (const st of steps) counts.set(st.agent, (counts.get(st.agent) ?? 0) + 1);
    return [...counts.entries()].map(([name, count]) => ({ name, count }));
  }, [steps]);

  const shownSteps = useMemo(() => (agentFilter === 'all' ? steps : steps.filter((st) => st.agent === agentFilter)), [steps, agentFilter]);
  const waitingStep = currentWaitingStep(steps);

  const filteredTests = useMemo(() => {
    if (filter === 'all') return tests;
    return tests.filter((t) => normalizeStatus(t.status) === filter);
  }, [tests, filter]);

  return (
    <div className="space-y-4 text-xs">
      {/* 1. Live Test & Tool Results (shown only once tests are queued/running/finished) */}
      {summary.total > 0 && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold text-foreground">Test &amp; Tool Status</div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setFilter('all')}
                className={`rounded-md border px-2 py-0.5 font-medium transition-colors ${
                  filter === 'all' ? 'border-primary bg-primary/10 text-primary' : 'bg-background text-muted-foreground hover:bg-muted/40'
                }`}
              >
                All ({summary.total})
              </button>
              {summary.running > 0 && (
                <button
                  type="button"
                  onClick={() => setFilter('running')}
                  className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-medium transition-colors ${
                    filter === 'running' ? 'border-blue-500 bg-blue-500/10 text-blue-500' : 'bg-background text-muted-foreground hover:bg-muted/40'
                  }`}
                >
                  <Loader2 className="h-3 w-3 animate-spin text-blue-500" />
                  Running ({summary.running})
                </button>
              )}
              <button
                type="button"
                onClick={() => setFilter('passed')}
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-medium transition-colors ${
                  filter === 'passed' ? 'border-emerald-500 bg-emerald-500/10 text-emerald-500' : 'bg-background text-muted-foreground hover:bg-muted/40'
                }`}
              >
                <CheckCircle2 className="h-3 w-3 text-emerald-500" />
                Passed ({summary.passed})
              </button>
              <button
                type="button"
                onClick={() => setFilter('failed')}
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-medium transition-colors ${
                  filter === 'failed' ? 'border-rose-500 bg-rose-500/10 text-rose-500' : 'bg-background text-muted-foreground hover:bg-muted/40'
                }`}
              >
                <XCircle className="h-3 w-3 text-rose-500" />
                Failed ({summary.failed})
              </button>
              {summary.blocked > 0 && (
                <button
                  type="button"
                  onClick={() => setFilter('blocked')}
                  className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-medium transition-colors ${
                    filter === 'blocked' ? 'border-amber-500 bg-amber-500/10 text-amber-500' : 'bg-background text-muted-foreground hover:bg-muted/40'
                  }`}
                >
                  <ShieldAlert className="h-3 w-3 text-amber-500" />
                  Blocked ({summary.blocked})
                </button>
              )}
            </div>
          </div>

          {filteredTests.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No tests match this filter." />
          ) : (
            <div className="max-h-[210px] space-y-1.5 overflow-y-auto pr-1">
              {filteredTests.map((t) => {
                const norm = normalizeStatus(t.status);
                return (
                  <div
                    key={t.id}
                    className={`flex items-start justify-between gap-2 rounded border p-2 ${
                      norm === 'failed' ? 'border-rose-400/50 bg-rose-500/5' : 'bg-background'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-foreground">{t.name}</span>
                        <Tag className="m-0 font-mono text-[10px]">{t.tool}</Tag>
                        <Tag color={STATUS_TAG[t.status] ?? 'default'} className="m-0 text-[10px]">
                          {t.status}
                        </Tag>
                      </div>
                      {(t.error || t.description) && (
                        <div className={`mt-0.5 text-[11px] ${norm === 'failed' ? 'text-rose-500' : 'text-muted-foreground'}`}>
                          {t.error || t.description}
                        </div>
                      )}
                    </div>
                    {t.durationMs != null && (
                      <span className="shrink-0 text-[10px] text-muted-foreground">{formatDuration(t.durationMs)}</span>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* 2. What happened, step by step, in plain words */}
      <div className={`space-y-2 ${summary.total > 0 ? 'border-t pt-3' : ''}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="font-semibold text-foreground">What happened, step by step</div>
            <div className="text-[11px] text-muted-foreground">
              Newest at the bottom. <span className="text-emerald-500">●</span> done <span className="ml-1 text-amber-500">●</span> waiting{' '}
              <span className="ml-1 text-rose-500">●</span> problem <span className="ml-1 text-slate-400">●</span> info
            </div>
          </div>
          {agentsInRun.length > 1 && (
            <div className="flex flex-wrap items-center gap-1">
              {[{ name: 'all', count: steps.length }, ...agentsInRun].map((a) => (
                <button
                  key={a.name}
                  type="button"
                  onClick={() => setAgentFilter(a.name)}
                  className={`rounded-md border px-2 py-0.5 text-[11px] transition-colors ${
                    agentFilter === a.name ? 'border-primary bg-primary/10 text-primary' : 'bg-background text-muted-foreground hover:bg-muted/40'
                  }`}
                >
                  {a.name === 'all' ? 'All' : a.name} ({a.count})
                </button>
              ))}
            </div>
          )}
        </div>

        {waitingStep && (
          <div className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-300">
            <strong>Now:</strong> {waitingStep.text}
            {waitingStep.detail ? ` · ${waitingStep.detail}` : ''}
          </div>
        )}

        {steps.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Nothing has happened yet." />
        ) : (
          <ol className="max-h-[min(60vh,480px)] space-y-1 overflow-auto rounded border bg-background p-2">
            {shownSteps.map((st, i) => (
              <li key={st.key} className="flex items-start gap-2.5 rounded px-1.5 py-1 hover:bg-muted/20">
                <span className="w-5 shrink-0 pt-0.5 text-right font-mono text-[10px] text-muted-foreground">{i + 1}</span>
                <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${TONE_DOT[st.tone]}`} />
                <div className="min-w-0 flex-1">
                  <div className="text-foreground">
                    <span className="font-medium">{st.text}</span>
                    <span className="ml-2 text-[10px] text-muted-foreground">{st.agent}</span>
                  </div>
                  {st.detail && <div className="break-words text-[11px] text-muted-foreground">{st.detail}</div>}
                </div>
                <span className="shrink-0 text-right font-mono text-[10px] text-muted-foreground">
                  {st.time}
                  {st.durationMs != null && st.durationMs > 0 && <span className="block">{formatDuration(st.durationMs)}</span>}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
