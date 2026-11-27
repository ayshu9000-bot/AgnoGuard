import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Input,
  Progress,
  Row,
  Select,
  Space,
  Switch,
  Tabs,
} from 'antd';
import { Check, Pause, Play, RotateCw, ShieldAlert, Square, Terminal, X } from 'lucide-react';
import { apiRequest, apiUrl } from '@/api/client';
import { describeError } from '@/api/errors';
import { useProduct, useRole, useSandboxLogs } from '@/api/queries';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { useAppToast } from '@/state/toast';
import { formatDuration, formatRelative } from '@/lib/utils';
import type {
  AutonomousSnapshot,
  ExecutionEventItem,
  PlannedTaskItem,
} from '@/types/autonomous';
import { ExplanationBox } from '@/features/products/SandboxCard';
import { AssessmentAgents } from './AssessmentAgents';
import { WorkflowArchitectureGraph, formatAgentName } from './WorkflowArchitectureGraph';

interface LiveExecutionMonitorProps {
  assessmentId: string;
  productId: string;
}

function renderTaskStatusBadge(status?: string | null) {
  const s = (status ?? '').trim().toLowerCase();
  if (s === 'completed' || s === 'done' || s === 'passed' || s === 'success') {
    return (
      <span className="inline-flex w-24 items-center justify-center rounded bg-emerald-600 px-2 py-1 text-[11px] font-semibold text-white shadow-sm">
        <Check className="mr-1 h-3 w-3 stroke-[2.5]" />
        completed
      </span>
    );
  }
  if (s === 'running' || s === 'active' || s === 'in_progress') {
    return (
      <span className="inline-flex w-24 items-center justify-center gap-1 rounded bg-blue-600 px-2 py-1 text-[11px] font-semibold text-white shadow-sm">
        <span className="h-1.5 w-1.5 rounded-full bg-white animate-ping" />
        running
      </span>
    );
  }
  if (s === 'blocked') {
    return (
      <span className="inline-flex w-24 items-center justify-center rounded bg-amber-600 px-2 py-1 text-[11px] font-semibold text-white shadow-sm">
        blocked
      </span>
    );
  }
  if (s === 'failed' || s === 'error') {
    return (
      <span className="inline-flex w-24 items-center justify-center rounded bg-rose-600 px-2 py-1 text-[11px] font-semibold text-white shadow-sm">
        <X className="mr-1 h-3 w-3 stroke-[2.5]" />
        failed
      </span>
    );
  }
  return (
    <span className="inline-flex w-24 items-center justify-center rounded bg-slate-600 px-2 py-1 text-[11px] font-semibold text-white shadow-sm">
      {s || 'planned'}
    </span>
  );
}

export function LiveExecutionMonitor({ assessmentId, productId }: LiveExecutionMonitorProps) {
  const isAdmin = useRole() === 'admin';
  const toast = useAppToast();
  const queryClient = useQueryClient();

  const [snapshot, setSnapshot] = useState<AutonomousSnapshot | null>(null);
  const [events, setEvents] = useState<ExecutionEventItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);

  // Right-side log panel controls
  const [paused, setPaused] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [sevFilter, setSevFilter] = useState('all');
  const [agentFilter, setAgentFilter] = useState('all');
  const [logSearch, setLogSearch] = useState('');

  const sandboxLogs = useSandboxLogs(productId, true);
  const sandbox = useProduct(productId).data?.sandbox;

  const lastSeqRef = useRef(0);
  const pausedRef = useRef(false);
  pausedRef.current = paused;
  const logEndRef = useRef<HTMLDivElement | null>(null);

  const loadSnapshot = async () => {
    try {
      const data = await apiRequest<AutonomousSnapshot>(`/assessments/${assessmentId}/autonomous`);
      setSnapshot(data);
      setEvents(data.events ?? []);
      const maxSeq = (data.events ?? []).reduce((m, e) => Math.max(m, e.seq), 0);
      lastSeqRef.current = maxSeq;
      setErr(null);
    } catch (e) {
      setErr(describeError(e).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSnapshot();
  }, [assessmentId]);

  useEffect(() => {
    let es: EventSource | null = null;
    let closed = false;
    let retryTimer: number | null = null;

    const connect = () => {
      if (closed) return;
      const url = apiUrl(`/assessments/${assessmentId}/autonomous/events?after_seq=${lastSeqRef.current}`);
      es = new EventSource(url, { withCredentials: true });

      es.onopen = () => setConnected(true);

      es.addEventListener('execution', (msg) => {
        try {
          const item = JSON.parse((msg as MessageEvent).data) as ExecutionEventItem;
          if (item.seq <= lastSeqRef.current) return;
          lastSeqRef.current = item.seq;
          if (!pausedRef.current) {
            setEvents((prev) => (prev.some((p) => p.seq === item.seq) ? prev : [...prev, item]));
          }
          if (item.eventType.startsWith('agent.') || item.eventType.startsWith('approval.') || item.eventType === 'assessment.completed') {
            void queryClient.invalidateQueries({ queryKey: ['assessments', assessmentId, 'agents'] });
          }
          if (
            item.eventType === 'agent.completed' ||
            item.eventType === 'agent.failed' ||
            item.eventType === 'approval.requested' ||
            item.eventType === 'approval.decided' ||
            item.eventType === 'governance.verdict' ||
            item.eventType === 'assessment.completed' ||
            item.eventType === 'error'
          ) {
            void loadSnapshot();
            void sandboxLogs.refetch();
          }
        } catch {
          /* ignore malformed event */
        }
      });

      es.addEventListener('end', () => {
        setConnected(false);
        void loadSnapshot();
        es?.close();
      });

      es.onerror = () => {
        setConnected(false);
        es?.close();
        if (!closed) {
          retryTimer = window.setTimeout(connect, 2000);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      es?.close();
    };
  }, [assessmentId]);

  useEffect(() => {
    if (autoScroll && !paused && logEndRef.current) {
      logEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [events.length, autoScroll, paused]);

  const handleApproval = async (approvalId: string, decision: 'approved' | 'denied') => {
    try {
      await apiRequest(`/assessments/${assessmentId}/autonomous/approve`, {
        method: 'POST',
        body: { approval_id: approvalId, decision },
      });
      toast.success(decision === 'approved' ? 'Approved — starting execution' : 'Plan rejected');
      void loadSnapshot();
    } catch (e) {
      toast.error('Approval failed', describeError(e).message);
    }
  };

  const handleCancel = async () => {
    try {
      await apiRequest(`/assessments/${assessmentId}/autonomous/cancel`, { method: 'POST' });
      toast.info('Assessment cancelled');
      void loadSnapshot();
    } catch (e) {
      toast.error('Cancel failed', describeError(e).message);
    }
  };

  const filteredEvents = useMemo(() => {
    const q = logSearch.trim().toLowerCase();
    return events.filter((e) => {
      if (sevFilter !== 'all' && e.severity !== sevFilter) return false;
      if (agentFilter !== 'all' && e.agentId !== agentFilter) return false;
      if (!q) return true;
      return (
        e.eventType.toLowerCase().includes(q) ||
        (e.agentId ?? '').toLowerCase().includes(q) ||
        JSON.stringify(e.details).toLowerCase().includes(q)
      );
    });
  }, [events, sevFilter, agentFilter, logSearch]);

  const agentOptions = useMemo(() => {
    const ids = Array.from(new Set(events.map((e) => e.agentId).filter(Boolean) as string[]));
    return [{ label: 'All Agents', value: 'all' }, ...ids.map((id) => ({ label: formatAgentName(id), value: id }))];
  }, [events]);

  if (loading) return <Card loading size="small" />;
  if (err || !snapshot) {
    return <Alert type="error" message="Unable to load live execution" description={err ?? 'Not found'} showIcon />;
  }

  const durationMs =
    snapshot.finishedAt && snapshot.startedAt
      ? Math.max(0, new Date(snapshot.finishedAt).getTime() - new Date(snapshot.startedAt).getTime())
      : Math.max(0, Date.now() - new Date(snapshot.startedAt).getTime());

  const isActive = snapshot.status === 'queued' || snapshot.status === 'running' || snapshot.status === 'paused';
  const findings = (snapshot.results?.findings ?? []) as Array<Record<string, unknown>>;
  const passport = snapshot.results?.releasePassport as Record<string, unknown> | undefined;

  return (
    <Row gutter={[16, 16]}>
      {/* LEFT / MAIN: Workflow Architecture, Approval Gate & Execution Details */}
      <Col xs={24} xl={15}>
        <Card
          size="small"
          className="min-h-[530px]"
          title={
            <div className="flex items-center gap-3">
              <span className="font-semibold text-sm tracking-tight text-foreground">Workflow &amp; Execution</span>
              <div className="inline-flex items-center gap-2 rounded-full border border-border/80 bg-muted/40 px-2.5 py-0.5 text-xs font-medium">
                <span
                  className={`h-2 w-2 rounded-full ${
                    snapshot.status === 'completed'
                      ? 'bg-emerald-500'
                      : snapshot.status === 'running'
                        ? 'bg-blue-500 animate-pulse'
                        : snapshot.status === 'paused'
                          ? 'bg-amber-500'
                          : snapshot.status === 'failed'
                            ? 'bg-rose-500'
                            : 'bg-slate-400'
                  }`}
                />
                <span className="font-medium capitalize text-foreground">{snapshot.status}</span>
                {connected && (
                  <>
                    <span className="text-muted-foreground/60">·</span>
                    <span className="flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-ping" />
                      Live Stream
                    </span>
                  </>
                )}
              </div>
            </div>
          }
          extra={
            <Space size="small">
              <Button size="small" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={() => void loadSnapshot()}>
                Refresh
              </Button>
              {isActive && (
                <Button size="small" danger icon={<Square className="h-3.5 w-3.5" />} onClick={() => void handleCancel()}>
                  Cancel
                </Button>
              )}
            </Space>
          }
        >
          {snapshot.pendingApprovals.length > 0 && (
            <Alert
              type="warning"
              showIcon
              className="mb-4"
              icon={<ShieldAlert className="h-4 w-4" />}
              message="Approval Required Before Execution"
              description={
                <div className="space-y-2">
                  {snapshot.pendingApprovals.map((ap) => (
                    <div key={ap.approvalId} className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs">
                        Action: <strong>{ap.action}</strong> ({ap.approvalId})
                      </span>
                      {isAdmin && (
                        <Space size="small">
                          <Button
                            type="primary"
                            size="small"
                            icon={<Check className="h-3.5 w-3.5" />}
                            onClick={() => void handleApproval(ap.approvalId, 'approved')}
                          >
                            Approve &amp; Run Testing
                          </Button>
                          <Button
                            danger
                            size="small"
                            icon={<X className="h-3.5 w-3.5" />}
                            onClick={() => void handleApproval(ap.approvalId, 'denied')}
                          >
                            Reject
                          </Button>
                        </Space>
                      )}
                    </div>
                  ))}
                </div>
              }
            />
          )}

          {snapshot.error && (
            <Alert type="error" message="Execution Error" description={snapshot.error} showIcon className="mb-4" />
          )}

          <Tabs
            size="small"
            defaultActiveKey="workflow"
            items={[
              {
                key: 'workflow',
                label: 'Workflow',
                children: (
                  <div className="space-y-3">
                    <WorkflowArchitectureGraph plan={snapshot.plan} overallStatus={snapshot.status} />
                    <Progress
                      percent={snapshot.progress}
                      status={snapshot.status === 'failed' ? 'exception' : snapshot.status === 'completed' ? 'success' : 'active'}
                    />
                  </div>
                ),
              },
              {
                key: 'agents',
                label: 'Agents',
                children: (
                  <div className="space-y-3">
                    <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs">
                      <span><span className="text-muted-foreground">Stage </span><span className="font-medium">{snapshot.currentStage}</span></span>
                      <span><span className="text-muted-foreground">Started </span><span className="font-medium">{formatRelative(snapshot.startedAt)}</span></span>
                      <span><span className="text-muted-foreground">Duration </span><span className="font-medium">{formatDuration(durationMs)}</span></span>
                    </div>
                    <AssessmentAgents assessmentId={assessmentId} events={events} />
                  </div>
                ),
              },
              {
                key: 'tasks',
                label: `Tasks (${snapshot.plan?.tasks?.length ?? 0})`,
                children: (
                  <DataTable<PlannedTaskItem>
                    rowKey="taskId"
                    pagination={false}
                    dataSource={snapshot.plan?.tasks ?? []}
                    columns={[
                      { title: 'Order', dataIndex: 'parallelGroup', width: 65, align: 'center' },
                      { title: 'Task', dataIndex: 'title', render: (t) => <span className="font-medium text-foreground">{t}</span> },
                      { title: 'Agent', dataIndex: 'agentName', render: (a) => <span className="font-medium text-foreground">{formatAgentName(a)}</span> },
                      {
                        title: 'Dependencies',
                        dataIndex: 'dependsOn',
                        render: (deps: string[]) => (deps.length ? deps.join(', ') : <span className="text-muted-foreground">None</span>),
                      },
                      {
                        title: 'Status',
                        dataIndex: 'status',
                        width: 120,
                        align: 'center',
                        render: (s: string) => renderTaskStatusBadge(s),
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'results',
                label: 'Results',
                children: (
                  <div className="space-y-3">
                    <Descriptions size="small" bordered column={{ xs: 1, sm: 2 }}>
                      <Descriptions.Item label="Verdict">
                        {snapshot.verdict ? <StatusTag status={snapshot.verdict} label={snapshot.verdict.toUpperCase()} /> : 'Pending'}
                      </Descriptions.Item>
                      <Descriptions.Item label="Passport ID">
                        <span className="font-mono text-xs">{String(passport?.passport_id ?? 'Pending')}</span>
                      </Descriptions.Item>
                      <Descriptions.Item label="Reasons" span={2}>
                        {(snapshot.results?.reasons ?? []).join(' · ') || '—'}
                      </Descriptions.Item>
                    </Descriptions>
                    <DataTable
                      rowKey={(r) => String(r.finding_id ?? r.fingerprint ?? Math.random())}
                      dataSource={findings}
                      columns={[
                        { title: 'Severity', dataIndex: 'severity', render: (s) => <StatusTag status={String(s)} label={String(s).toUpperCase()} /> },
                        { title: 'Title', dataIndex: 'title' },
                        { title: 'Source', dataIndex: 'source', render: (s) => <span className="font-mono text-xs">{String(s)}</span> },
                      ]}
                    />
                  </div>
                ),
              },
            ]}
          />
        </Card>
      </Col>

      {/* RIGHT SIDE PANEL: Live Execution Logs & Sandbox Logs */}
      <Col xs={24} xl={9}>
        <Card
          size="small"
          className="h-[530px] flex flex-col justify-between overflow-hidden"
          title={
            <Space size="small">
              <Terminal className="h-4 w-4 text-primary" />
              <span>Live Logs & Sandbox</span>
            </Space>
          }
          extra={
            <Space size="small">
              <Button
                size="small"
                icon={paused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                onClick={() => setPaused((p) => !p)}
              >
                {paused ? 'Resume' : 'Pause'}
              </Button>
              <Switch size="small" checked={autoScroll} onChange={setAutoScroll} title="Auto-scroll" />
            </Space>
          }
        >
          <Tabs
            size="small"
            items={[
              {
                key: 'exec-logs',
                label: `Execution Logs (${filteredEvents.length})`,
                children: (
                  <div className="space-y-2">
                    <Space wrap size="small">
                      <Input
                        size="small"
                        placeholder="Search…"
                        value={logSearch}
                        onChange={(e) => setLogSearch(e.target.value)}
                        style={{ width: 130 }}
                        allowClear
                      />
                      <Select
                        size="small"
                        value={sevFilter}
                        onChange={setSevFilter}
                        style={{ width: 105 }}
                        options={[
                          { label: 'All', value: 'all' },
                          { label: 'Info', value: 'info' },
                          { label: 'Success', value: 'success' },
                          { label: 'Warning', value: 'warning' },
                          { label: 'Error', value: 'error' },
                        ]}
                      />
                      <Select size="small" value={agentFilter} onChange={setAgentFilter} style={{ width: 120 }} options={agentOptions} />
                    </Space>

                    <div className="h-[370px] overflow-y-auto rounded border bg-muted/20 p-2 font-mono text-[11px] space-y-1">
                      {filteredEvents.length === 0 ? (
                        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No logs" />
                      ) : (
                        filteredEvents.map((ev) => (
                          <div key={ev.seq} className="border-b border-border/40 pb-1 last:border-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-muted-foreground">#{ev.seq}</span>
                              <span className="text-muted-foreground">{new Date(ev.timestamp).toLocaleTimeString()}</span>
                              <StatusTag status={ev.severity} label={ev.severity.toUpperCase()} />
                              <span className="font-semibold">{ev.eventType}</span>
                              {ev.agentId && <span className="text-muted-foreground font-medium">[{formatAgentName(ev.agentId)}]</span>}
                            </div>
                            {Object.keys(ev.details ?? {}).length > 0 && (
                              <div className="text-muted-foreground break-all">{JSON.stringify(ev.details)}</div>
                            )}
                          </div>
                        ))
                      )}
                      <div ref={logEndRef} />
                    </div>
                  </div>
                ),
              },
              {
                key: 'sandbox-logs',
                label: 'Sandbox Logs',
                children: (
                  <div className="space-y-2">
                    {sandbox?.status === 'failed' && (
                      <ExplanationBox productId={productId} explanation={sandbox.explanation ?? null} />
                    )}
                    <div className="flex justify-end">
                      <Button size="small" icon={<RotateCw className="h-3 w-3" />} onClick={() => void sandboxLogs.refetch()}>
                        Refresh Sandbox Logs
                      </Button>
                    </div>
                    <pre className="h-[370px] overflow-auto rounded border bg-muted/20 p-2.5 font-mono text-[11px] whitespace-pre-wrap break-words">
                      {sandboxLogs.isPending
                        ? 'Loading sandbox logs…'
                        : sandboxLogs.isError
                          ? 'No sandbox logs available yet.'
                          : sandboxLogs.data || 'No sandbox output recorded.'}
                    </pre>
                  </div>
                ),
              },
            ]}
          />
        </Card>
      </Col>
    </Row>
  );
}
