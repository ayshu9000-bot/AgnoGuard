import { useMemo, useState } from 'react';
import { Alert, Button, Card, Empty, Tabs, Tag } from 'antd';
import { AlertCircle, Bot, CheckCircle2, ChevronDown, ChevronRight, Clock, FileText, RefreshCw, Terminal, X } from 'lucide-react';
import type { AutonomousSnapshot, ExecutionEventItem, PlannedTaskItem } from '@/types/autonomous';
import { formatDuration } from '@/lib/utils';
import { logTabs, useToolLogs } from './toolLogs';
import { formatAgentName } from './WorkflowArchitectureGraph';

interface NodeInspectorPanelProps {
  assessmentId: string;
  selectedNodeId: string;
  snapshot: AutonomousSnapshot;
  events: ExecutionEventItem[];
  onClose: () => void;
}

const STATUS_COLOR: Record<string, string> = {
  completed: 'success',
  passed: 'success',
  done: 'success',
  running: 'processing',
  in_progress: 'processing',
  failed: 'error',
  error: 'error',
  blocked: 'warning',
  awaiting_approval: 'warning',
  planned: 'default',
};

function friendlyStepLabel(ev: ExecutionEventItem): { title: string; detail: string | null } {
  const d = (ev.details ?? {}) as Record<string, unknown>;
  const detailText =
    (typeof d.error === 'string' && d.error) ||
    (typeof d.summary === 'string' && d.summary) ||
    (typeof d.message === 'string' && d.message) ||
    (typeof d.title === 'string' && d.title) ||
    (typeof d.reason === 'string' && d.reason) ||
    null;

  const toolName = typeof d.tool === 'string' ? d.tool : typeof d.scanner === 'string' ? d.scanner : null;
  const agent = ev.agentId ? formatAgentName(ev.agentId) : 'Agent';

  switch (ev.eventType) {
    case 'assessment.created':
      return { title: 'Assessment created', detail: detailText };
    case 'source.validation.completed':
      return { title: 'Source code validated & ready', detail: null };
    case 'orchestrator.plan.generated':
      return { title: 'Execution plan created', detail: detailText };
    case 'agent.selected':
      return { title: `${agent} assigned`, detail: detailText };
    case 'task.assigned':
      return { title: `Task prepared: ${typeof d.title === 'string' ? d.title : ''}`, detail: null };
    case 'agent.started':
      return { title: `${agent} started working`, detail: detailText };
    case 'agent.completed':
      return { title: `${agent} finished`, detail: detailText };
    case 'agent.failed':
      return { title: `${agent} encountered an error`, detail: detailText };
    case 'tool.started':
      return { title: `Running ${toolName ?? 'tool'}`, detail: detailText };
    case 'tool.completed':
      return { title: `${toolName ?? 'Tool'} finished`, detail: detailText };
    case 'tool.failed':
      return { title: `${toolName ?? 'Tool'} failed`, detail: detailText };
    case 'approval.requested':
      return { title: 'Waiting for your approval', detail: detailText };
    case 'approval.decided':
      return { title: `Approval ${ev.status}`, detail: detailText };
    case 'governance.verdict':
      return { title: 'Final release verdict decided', detail: detailText };
    case 'assessment.completed':
      return { title: 'Assessment complete', detail: detailText };
    default:
      return { title: ev.eventType.replace(/\./g, ' '), detail: detailText };
  }
}

export function NodeInspectorPanel({ assessmentId, selectedNodeId, snapshot, events, onClose }: NodeInspectorPanelProps) {
  const tasks = snapshot.plan?.tasks ?? [];
  const task: PlannedTaskItem | undefined = tasks.find((t) => t.taskId === selectedNodeId);
  const isStart = selectedNodeId === 'start';
  const isEnd = selectedNodeId === 'end';

  const title = isStart ? 'Intake & Discovery' : isEnd ? 'Release Passport & Verdict' : task?.title ?? selectedNodeId;
  const agentName = isStart
    ? 'Orchestrator Agent'
    : isEnd
      ? 'Policy Engine & Evidence Auditor'
      : formatAgentName(task?.agentName ?? task?.agentId);
  const status = isStart ? 'completed' : isEnd ? snapshot.status : task?.status ?? 'planned';

  const [expandedSeq, setExpandedSeq] = useState<number | null>(null);
  const logsQuery = useToolLogs(assessmentId, events.length);
  const loadingLogs = logsQuery.isFetching;
  const loadToolLogs = () => logsQuery.refetch();

  // Only the checks this node ran: the backend says which plan task each run belongs to.
  const toolLogs = useMemo(() => (logsQuery.data?.items ?? []).filter((r) => r.taskId === selectedNodeId), [logsQuery.data, selectedNodeId]);
  const nodeTests = useMemo(() => {
    const ids = new Set(toolLogs.map((r) => r.runId));
    return (logsQuery.data?.tests ?? []).filter((t) => ids.has(t.runId));
  }, [logsQuery.data, toolLogs]);

  const nodeEvents = useMemo(() => {
    return events.filter((ev) => {
      if (isStart) {
        return (
          ev.eventType.startsWith('assessment.created') ||
          ev.eventType.startsWith('source.') ||
          ev.eventType.startsWith('orchestrator.plan') ||
          ev.eventType === 'agent.selected'
        );
      }
      if (isEnd) {
        return (
          ev.eventType.startsWith('governance.') ||
          ev.eventType.startsWith('release_passport') ||
          ev.eventType === 'assessment.completed' ||
          ev.agentId === 'policy-engine' ||
          ev.agentId === 'evidence-auditor'
        );
      }
      if (ev.taskId && ev.taskId === selectedNodeId) return true;
      if (!ev.taskId && task?.agentId && ev.agentId === task.agentId) return true;
      if (!ev.taskId && task?.organization && ev.organization === task.organization) return true;
      return false;
    });
  }, [events, isStart, isEnd, selectedNodeId, task]);

  // Collect any explicit AI or tool errors in this node so they are shown front-and-center
  const nodeErrors = useMemo(() => {
    const errs: string[] = [];
    for (const ev of nodeEvents) {
      if (ev.status === 'failed' || ev.status === 'error' || ev.eventType.endsWith('.failed')) {
        const d = (ev.details ?? {}) as Record<string, unknown>;
        const msg = String(d.error ?? d.message ?? d.summary ?? `${ev.eventType} failed`);
        if (!errs.includes(msg)) errs.push(msg);
      }
    }
    const activity = task?.agentId ? snapshot.agentActivity?.find((a) => a.agentId === task.agentId) : undefined;
    if (activity?.error && !errs.includes(activity.error)) {
      errs.push(activity.error);
    }
    for (const run of toolLogs) {
      if (run.error && !errs.includes(run.error)) {
        errs.push(`${run.tool}: ${run.error}`);
      }
    }
    return errs;
  }, [nodeEvents, snapshot.agentActivity, task, toolLogs]);

  const separateToolTabs = useMemo(() => logTabs(toolLogs), [toolLogs]);

  const allFindings = (snapshot.results?.findings ?? []) as Array<Record<string, unknown>>;
  const nodeFindings = useMemo(() => {
    if (isStart) return [];
    if (isEnd) return allFindings;
    // What this node's own checks reported as failed, then findings filed under its domain.
    const fromChecks = nodeTests
      .filter((t) => t.status === 'failed' || t.status === 'error')
      .map((t) => ({ title: t.name, description: t.error || t.description, severity: t.severity }) as Record<string, unknown>);
    const fromDomain = allFindings.filter((f) => {
      const domain = String(f.domain ?? f.organization ?? f.category ?? '').toLowerCase();
      if (task?.organization && domain.includes(task.organization.toLowerCase())) return true;
      if (task?.domain && domain.includes(task.domain.toLowerCase())) return true;
      return false;
    });
    return [...fromChecks, ...fromDomain];
  }, [allFindings, isStart, isEnd, task, nodeTests]);

  return (
    <Card
      size="small"
      className="mt-4 border-blue-500/40 bg-muted/10 shadow-sm"
      title={
        <div className="flex flex-wrap items-center gap-2">
          <Bot className="h-4 w-4 text-primary" />
          <span className="text-sm font-semibold">{title}</span>
          <Tag color={STATUS_COLOR[status] ?? 'default'} className="m-0 text-[11px]">
            {status}
          </Tag>
          <span className="text-xs font-normal text-muted-foreground">· {agentName}</span>
        </div>
      }
      extra={
        <div className="flex items-center gap-1">
          <Button
            type="text"
            size="small"
            icon={<RefreshCw className={`h-3.5 w-3.5 ${loadingLogs ? 'animate-spin' : ''}`} />}
            onClick={() => void loadToolLogs()}
            title="Refresh tool logs"
          />
          <Button type="text" size="small" icon={<X className="h-3.5 w-3.5" />} onClick={onClose} aria-label="Close" />
        </div>
      }
    >
      {nodeErrors.length > 0 && (
        <Alert
          type="error"
          showIcon
          icon={<AlertCircle className="h-4 w-4" />}
          className="mb-3"
          message="Error in this stage"
          description={
            <ul className="list-disc pl-4 text-xs">
              {nodeErrors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          }
        />
      )}

      <Tabs
        size="small"
        defaultActiveKey="steps"
        items={[
          {
            key: 'steps',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <FileText className="h-3.5 w-3.5" />
                What Happened ({nodeEvents.length})
              </span>
            ),
            children:
              nodeEvents.length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Waiting for this stage to start..." />
              ) : (
                <div className="max-h-[260px] space-y-2 overflow-y-auto pr-1 text-xs">
                  {nodeEvents.map((ev) => {
                    const { title: stepTitle, detail } = friendlyStepLabel(ev);
                    const isErr = ev.status === 'failed' || ev.status === 'error';
                    const d = (ev.details ?? {}) as Record<string, unknown>;
                    const hasDetails = Object.keys(d).length > 0;
                    const isExpanded = expandedSeq === ev.seq;

                    const domains = Array.isArray(d.domains) ? (d.domains as string[]) : null;
                    const selectedAgents = Array.isArray(d.selectedAgents) ? (d.selectedAgents as string[]) : null;
                    const toolsList = Array.isArray(d.tools) ? (d.tools as string[]) : null;
                    const deps = Array.isArray(d.dependsOn) ? (d.dependsOn as string[]) : null;
                    const checksList = Array.isArray(d.checks) ? (d.checks as string[]) : null;

                    return (
                      <div
                        key={ev.seq}
                        className={`rounded border p-2.5 transition-colors ${
                          isErr ? 'border-rose-300 bg-rose-50/60 dark:bg-rose-950/20' : 'bg-background'
                        } ${hasDetails ? 'cursor-pointer hover:border-primary/60' : ''}`}
                        onClick={() => hasDetails && setExpandedSeq((prev) => (prev === ev.seq ? null : ev.seq))}
                      >
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              {hasDetails && (
                                isExpanded ? <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" /> : <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
                              )}
                              <span className="font-medium text-foreground">{stepTitle}</span>
                              <Tag color={STATUS_COLOR[ev.status] ?? 'default'} className="m-0 text-[10px]">
                                {ev.status}
                              </Tag>
                            </div>
                            {detail && <div className="mt-1 pl-5 text-[11px] text-muted-foreground">{detail}</div>}
                          </div>
                          <div className="shrink-0 text-right text-[10px] text-muted-foreground">
                            <div>{ev.timestamp ? new Date(ev.timestamp).toLocaleTimeString() : '—'}</div>
                            {ev.durationMs != null && (
                              <div className="inline-flex items-center gap-0.5">
                                <Clock className="h-2.5 w-2.5" />
                                {formatDuration(ev.durationMs)}
                              </div>
                            )}
                          </div>
                        </div>

                        {isExpanded && hasDetails && (
                          <div className="mt-2 space-y-1.5 border-t pt-2 pl-5 text-[11px] text-muted-foreground">
                            {d.taskPrompt != null && (
                              <div><strong className="text-foreground">Goal:</strong> {String(d.taskPrompt)}</div>
                            )}
                            {domains && domains.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1">
                                <strong className="text-foreground">Planned Domains:</strong>
                                {domains.map((dom) => <Tag key={dom} className="m-0 text-[10px]">{dom.toUpperCase()}</Tag>)}
                              </div>
                            )}
                            {selectedAgents && selectedAgents.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1">
                                <strong className="text-foreground">Assigned Agents:</strong>
                                {selectedAgents.map((ag) => <Tag key={ag} color="blue" className="m-0 text-[10px]">{formatAgentName(ag)}</Tag>)}
                              </div>
                            )}
                            {toolsList && toolsList.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1">
                                <strong className="text-foreground">Planned Tools:</strong>
                                {toolsList.map((tl) => <Tag key={tl} className="m-0 font-mono text-[10px]">{tl}</Tag>)}
                              </div>
                            )}
                            {checksList && checksList.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1">
                                <strong className="text-foreground">Checks:</strong>
                                {checksList.map((ck) => <Tag key={ck} className="m-0 text-[10px]">{ck}</Tag>)}
                              </div>
                            )}
                            {deps && (
                              <div>
                                <strong className="text-foreground">Waits for:</strong> {deps.length > 0 ? deps.join(', ') : 'Nothing (runs immediately)'}
                              </div>
                            )}
                            {d.model != null && (
                              <div><strong className="text-foreground">Model:</strong> <code className="font-mono">{String(d.model)}</code></div>
                            )}
                            {d.requiresApproval != null && (
                              <div><strong className="text-foreground">Approval needed:</strong> {d.requiresApproval ? 'Yes' : 'No'}</div>
                            )}
                            {d.summary != null && (
                              <div><strong className="text-foreground">Summary:</strong> {String(d.summary)}</div>
                            )}
                            {d.error != null && (
                              <div className="text-rose-500"><strong>Error:</strong> {String(d.error)}</div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ),
          },
          {
            key: 'tool-logs',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <Terminal className="h-3.5 w-3.5" />
                Separate Tool Logs ({separateToolTabs.length})
              </span>
            ),
            children:
              separateToolTabs.length === 0 ? (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={isStart || isEnd ? 'This step runs no tools.' : 'This step has not run any tools yet.'}
                />
              ) : (
                <Tabs
                  size="small"
                  type="card"
                  items={separateToolTabs.map((t) => ({
                    key: t.key,
                    label: (
                      <span className="inline-flex items-center gap-1.5 text-xs">
                        <span>{t.label}</span>
                        <Tag color={STATUS_COLOR[t.status] ?? 'default'} className="m-0 text-[10px]">
                          {t.status}
                        </Tag>
                      </span>
                    ),
                    children: (
                      <div className="space-y-2">
                        {t.error && <Alert type="error" showIcon message={t.error} />}
                        <pre className="max-h-[260px] overflow-auto whitespace-pre-wrap break-words rounded border bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-100">
                          {t.content}
                        </pre>
                      </div>
                    ),
                  }))}
                />
              ),
          },
          {
            key: 'findings',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Findings ({nodeFindings.length})
              </span>
            ),
            children:
              nodeFindings.length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No issues reported by this stage." />
              ) : (
                <div className="max-h-[240px] space-y-1.5 overflow-y-auto text-xs">
                  {nodeFindings.map((f, idx) => (
                    <div key={idx} className="flex items-start justify-between gap-2 rounded border bg-background p-2.5">
                      <div>
                        <div className="font-medium text-foreground">{String(f.title ?? f.name ?? 'Finding')}</div>
                        {f.description != null && (
                          <div className="mt-0.5 text-[11px] text-muted-foreground">{String(f.description)}</div>
                        )}
                      </div>
                      <Tag color="warning" className="m-0 shrink-0 text-[10px]">
                        {String(f.severity ?? 'info')}
                      </Tag>
                    </div>
                  ))}
                </div>
              ),
          },
        ]}
      />
    </Card>
  );
}
