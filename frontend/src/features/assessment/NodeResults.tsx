import { useMemo, useState } from 'react';
import { Empty, Tag } from 'antd';
import { CheckCircle2, ChevronDown, ChevronRight, CircleDashed, ShieldAlert, XCircle } from 'lucide-react';
import { useAssessmentAgents } from '@/api/queries';
import type { AutonomousSnapshot, ExecutionEventItem, PlannedTaskItem } from '@/types/autonomous';
import { formatDuration } from '@/lib/utils';
import { type ToolRun, type ToolTestResult, useToolLogs } from './toolLogs';
import { formatAgentName } from './WorkflowArchitectureGraph';

const DONE = new Set(['completed', 'failed', 'passed', 'done', 'error', 'skipped', 'blocked']);

function resultIcon(status: string) {
  if (status === 'passed' || status === 'completed') return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" />;
  if (status === 'failed' || status === 'error') return <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-500" />;
  if (status === 'blocked' || status === 'skipped') return <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-amber-500" />;
  return <CircleDashed className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />;
}

const SEVERITY_COLOR: Record<string, string> = { critical: 'red', high: 'volcano', medium: 'orange', low: 'gold', info: 'default' };
const STATUS_COLOR: Record<string, string> = { completed: 'green', passed: 'green', failed: 'red', error: 'red', running: 'processing', blocked: 'orange', skipped: 'default' };

/**
 * Results, step by step: every workflow node that has finished, in plan order, with what its
 * checks found and their raw output. Stays on screen; nothing needs to be selected.
 */
export function NodeResults({ assessmentId, snapshot, events }: { assessmentId: string; snapshot: AutonomousSnapshot; events: ExecutionEventItem[] }) {
  const logs = useToolLogs(assessmentId, events.length);
  const agents = useAssessmentAgents(assessmentId);

  const tasks = useMemo(
    () => [...(snapshot.plan?.tasks ?? [])].sort((a, b) => a.parallelGroup - b.parallelGroup),
    [snapshot.plan],
  );
  const runsByTask = useMemo(() => {
    const m = new Map<string, ToolRun[]>();
    for (const r of logs.data?.items ?? []) if (r.taskId) m.set(r.taskId, [...(m.get(r.taskId) ?? []), r]);
    return m;
  }, [logs.data]);
  const testsByRun = useMemo(() => {
    const m = new Map<string, ToolTestResult[]>();
    for (const t of logs.data?.tests ?? []) m.set(t.runId, [...(m.get(t.runId) ?? []), t]);
    return m;
  }, [logs.data]);
  const aiByAgent = useMemo(() => new Map((agents.data?.items ?? []).map((a) => [a.id, a])), [agents.data]);

  const finished = tasks.filter((t) => DONE.has(t.status) || runsByTask.has(t.taskId));
  if (finished.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No step has finished yet. Results appear here one by one as each step completes." />;
  }

  return (
    <div className="space-y-2">
      <div className="text-[11px] text-muted-foreground">
        {finished.length} of {tasks.length} steps finished. Each step lists what its checks found.
      </div>
      {finished.map((t, i) => (
        <StepCard
          key={t.taskId}
          index={i + 1}
          task={t}
          runs={runsByTask.get(t.taskId) ?? []}
          testsByRun={testsByRun}
          aiConnected={aiByAgent.get(t.agentId)?.aiConnected ?? null}
          aiError={aiByAgent.get(t.agentId)?.aiError ?? null}
          defaultOpen={i === finished.length - 1}
        />
      ))}
    </div>
  );
}

function StepCard({
  index,
  task,
  runs,
  testsByRun,
  aiConnected,
  aiError,
  defaultOpen,
}: {
  index: number;
  task: PlannedTaskItem;
  runs: ToolRun[];
  testsByRun: Map<string, ToolTestResult[]>;
  aiConnected: boolean | null;
  aiError: string | null;
  defaultOpen: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [logOpen, setLogOpen] = useState<string | null>(null);
  const tests = runs.flatMap((r) => testsByRun.get(r.runId) ?? []);
  const failed = tests.filter((x) => x.status === 'failed' || x.status === 'error').length;
  const passed = tests.filter((x) => x.status === 'passed' || x.status === 'completed').length;

  return (
    <div className={`rounded-lg border ${failed ? 'border-rose-500/40' : ''} bg-background`}>
      <button type="button" onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2 px-3 py-2 text-left">
        {open ? <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" /> : <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />}
        <span className="font-mono text-[11px] text-muted-foreground">{index}.</span>
        <span className="min-w-0 flex-1 truncate text-xs font-semibold text-foreground">{task.title}</span>
        <span className="hidden text-[11px] text-muted-foreground sm:inline">{formatAgentName(task.agentName ?? task.agentId)}</span>
        {aiConnected === false && <Tag color="orange" className="m-0 text-[10px]" title={aiError ?? undefined}>AI not connected</Tag>}
        {tests.length > 0 && (
          <span className="text-[11px]">
            <span className="text-emerald-500">{passed} passed</span>
            {failed > 0 && <span className="text-rose-500"> · {failed} failed</span>}
          </span>
        )}
        <Tag color={STATUS_COLOR[task.status] ?? 'default'} className="m-0 text-[10px]">{task.status}</Tag>
      </button>

      {open && (
        <div className="space-y-2 border-t px-3 py-2 text-xs">
          {aiConnected === false && aiError && (
            <div className="rounded border border-orange-500/40 bg-orange-500/10 px-2 py-1.5 text-[11px] text-orange-300">
              The tools ran, but the AI part of this step did not: {aiError}
            </div>
          )}
          {runs.length === 0 ? (
            <div className="text-muted-foreground">This step ran no checks of its own.</div>
          ) : (
            runs.map((run) => {
              const results = testsByRun.get(run.runId) ?? [];
              return (
                <div key={run.runId} className="space-y-1">
                  <div className="flex items-center gap-2">
                    {resultIcon(run.status)}
                    <span className="font-medium text-foreground">{run.tool}</span>
                    <span className="text-muted-foreground">({run.capability})</span>
                    {run.error && <span className="truncate text-rose-500" title={run.error}>{run.error}</span>}
                  </div>
                  {results.length > 0 && (
                    <ul className="space-y-1 pl-5">
                      {results.map((r) => (
                        <li key={r.id} className="flex items-start gap-2">
                          {resultIcon(r.status)}
                          <div className="min-w-0 flex-1">
                            <span className="text-foreground">{r.name}</span>
                            {(r.error || r.description) && <div className="text-[11px] text-muted-foreground">{r.error || r.description}</div>}
                          </div>
                          {r.severity && r.severity !== 'info' && (
                            <Tag color={SEVERITY_COLOR[r.severity] ?? 'default'} className="m-0 text-[10px] uppercase">{r.severity}</Tag>
                          )}
                          {r.durationMs != null && <span className="shrink-0 text-[10px] text-muted-foreground">{formatDuration(r.durationMs)}</span>}
                        </li>
                      ))}
                    </ul>
                  )}
                  {run.logs.map((lf) => {
                    const key = `${run.runId}-${lf.name}`;
                    return (
                      <div key={key} className="pl-5">
                        <button type="button" className="text-[11px] text-primary hover:underline" onClick={() => setLogOpen((k) => (k === key ? null : key))}>
                          {logOpen === key ? 'Hide' : 'Show'} {lf.label || lf.name}
                        </button>
                        {logOpen === key && (
                          <pre className="mt-1 max-h-[260px] overflow-auto whitespace-pre-wrap break-words rounded border bg-slate-950 p-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
                            {lf.content || 'No log lines recorded.'}
                          </pre>
                        )}
                      </div>
                    );
                  })}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
