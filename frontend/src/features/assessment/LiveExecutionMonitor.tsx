import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Progress,
  Row,
  Select,
  Space,
  Switch,
  Tabs,
} from 'antd';
import { Check, Download, ExternalLink, FileText, Monitor, Pause, Play, RotateCw, ShieldAlert, Square, Terminal, X } from 'lucide-react';
import { endpoints } from '@/api/endpoints';
import { apiRequest, apiUrl } from '@/api/client';
import { describeError } from '@/api/errors';
import { useProduct, useRebuildReport, useRole, useSandboxLogs } from '@/api/queries';
import { productService } from '@/api/services';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { useAppToast } from '@/state/toast';
import { formatDuration, formatRelative } from '@/lib/utils';
import type {
  AutonomousSnapshot,
  ExecutionEventItem,
} from '@/types/autonomous';
import { ExplanationBox } from '@/features/products/SandboxCard';
import { UploadProblemList, hasUploadProblems } from '@/features/products/UploadProblems';
import { AssessmentAgents } from './AssessmentAgents';
import { ExecutionTimelinePanel } from './ExecutionTimelinePanel';
import { NodeResults } from './NodeResults';
import { NodeInspectorPanel } from './NodeInspectorPanel';
import { WorkflowArchitectureGraph, formatAgentName } from './WorkflowArchitectureGraph';

interface LiveExecutionMonitorProps {
  assessmentId: string;
  productId: string;
}

export function LiveExecutionMonitor({ assessmentId, productId }: LiveExecutionMonitorProps) {
  const isAdmin = useRole() === 'admin';
  const toast = useAppToast();
  const queryClient = useQueryClient();
  const rebuildReport = useRebuildReport();

  const [snapshot, setSnapshot] = useState<AutonomousSnapshot | null>(null);
  const [events, setEvents] = useState<ExecutionEventItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  // Right-side log panel controls
  const [paused, setPaused] = useState(false);
  const [autoScroll, setAutoScroll] = useState(true);
  const [sevFilter, setSevFilter] = useState('all');
  const [agentFilter, setAgentFilter] = useState('all');
  const [logSearch, setLogSearch] = useState('');

  const sandboxLogs = useSandboxLogs(productId, true);
  const productData = useProduct(productId).data;
  const sandbox = productData?.sandbox;
  const liveAppUrl = productData?.target?.url || (sandbox?.status === 'running' ? sandbox.url : null);
  // Why no app will appear, when that is already known: nothing to build, or a problem with the upload.
  const noAppReason = sandbox && !sandbox.needed ? sandbox.detail ?? 'No app to run' : null;
  const uploadProblems = productData && hasUploadProblems(productData);
  const [previewNonce, setPreviewNonce] = useState(0);
  const [uiRuns, setUiRuns] = useState<Array<{
    runId: string;
    tool: string;
    status: string;
    statusDetail: string | null;
    screenshots?: Array<{ name: string; label: string; url: string }>;
  }>>([]);

  useEffect(() => {
    let active = true;
    apiRequest<{ items: Array<{ runId: string; capability: string; tool: string; status: string; statusDetail: string | null; screenshots?: Array<{ name: string; label: string; url: string }> }> }>(
      endpoints.assessmentToolLogs(assessmentId),
    )
      .then((res) => {
        if (!active) return;
        setUiRuns((res.items ?? []).filter((r) => r.capability === 'ui'));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [assessmentId, events.length]);

  const lastSeqRef = useRef(0);
  const pausedRef = useRef(false);
  pausedRef.current = paused;
  const logEndRef = useRef<HTMLDivElement | null>(null);

  const loadSnapshot = async () => {
    try {
      const data = await apiRequest<AutonomousSnapshot>(endpoints.assessmentAutonomous(assessmentId));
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
      const url = apiUrl(endpoints.assessmentAutonomousEvents(assessmentId, lastSeqRef.current));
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
      await apiRequest(endpoints.assessmentAutonomousApprove(assessmentId), {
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
      await apiRequest(endpoints.assessmentAutonomousCancel(assessmentId), { method: 'POST' });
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
  const planDomains = (snapshot.plan?.domains ?? []) as string[];
  const showLiveAppTab = Boolean(liveAppUrl) || planDomains.length === 0 || planDomains.includes('qa');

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

          {/* Tester Summary Strip */}
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/80 bg-muted/25 px-3 py-2 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-muted-foreground">Verdict:</span>
              {/* One verdict: the report's. The agent workflow's own pass is not shown when checks were not run. */}
              {productData?.assessment?.answer?.verdict ? (
                <StatusTag status={productData.assessment.answer.verdict} label={productData.assessment.answer.verdict.toUpperCase()} />
              ) : (
                <span className="rounded bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {isActive ? 'In Progress' : 'Not final yet'}
                </span>
              )}
              {productData?.assessment?.answer?.headline ? (
                <span className="text-muted-foreground">· {productData.assessment.answer.headline}</span>
              ) : (snapshot.results?.reasons ?? []).length > 0 ? (
                <span className="text-muted-foreground">· {(snapshot.results?.reasons ?? [])[0]}</span>
              ) : null}
            </div>
            <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
              <span>
                Findings: <strong className="text-foreground">{findings.length}</strong>
              </span>
              <span>
                Duration: <strong className="text-foreground">{formatDuration(durationMs)}</strong>
              </span>
              {snapshot.status === 'completed' && (() => {
                const rep = productData?.assessment?.report;
                const repBuilding = rep && (rep.status === 'waiting' || rep.status === 'queued' || rep.status === 'building');
                if (rep?.status === 'done' && rep.id) {
                  return (
                    <Space size={4}>
                      <a
                        href={productService.reportUrl(rep.id, 'html')}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="inline-flex items-center gap-1 rounded border border-primary/40 bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary hover:bg-primary/20"
                      >
                        <FileText className="h-3 w-3" />
                        Report (HTML)
                      </a>
                      <a
                        href={productService.reportUrl(rep.id, 'pdf')}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="inline-flex items-center gap-1 rounded border border-border bg-background px-2 py-0.5 text-[11px] font-medium text-foreground hover:bg-muted/40"
                      >
                        <Download className="h-3 w-3" />
                        PDF
                      </a>
                    </Space>
                  );
                }
                return (
                  <Button
                    size="small"
                    icon={<FileText className="h-3 w-3" />}
                    loading={Boolean(repBuilding) || rebuildReport.isPending}
                    onClick={() => rebuildReport.mutate(assessmentId)}
                  >
                    {repBuilding ? 'Building Report…' : 'Generate Report'}
                  </Button>
                );
              })()}
            </div>
          </div>

          <Tabs
            size="small"
            defaultActiveKey={isActive ? 'timeline-tests' : 'results'}
            items={[
              {
                key: 'results',
                label: 'Results & Checks',
                children: (
                  <div className="space-y-3">
                    <NodeResults assessmentId={assessmentId} snapshot={snapshot} events={events} />
                    {findings.length > 0 && (
                      <div className="space-y-1.5 pt-1">
                        <div className="text-xs font-semibold text-foreground">Findings ({findings.length})</div>
                        <DataTable
                          rowKey={(r) => String(r.finding_id ?? r.fingerprint ?? Math.random())}
                          dataSource={findings}
                          columns={[
                            { title: 'Severity', dataIndex: 'severity', width: 110, render: (s) => <StatusTag status={String(s)} label={String(s).toUpperCase()} /> },
                            { title: 'Title', dataIndex: 'title' },
                            { title: 'Source', dataIndex: 'source', width: 130, render: (s) => <span className="font-mono text-xs">{String(s)}</span> },
                          ]}
                        />
                      </div>
                    )}
                    {Boolean(passport?.passport_id) && (
                      <div className="flex items-center justify-end gap-2 pt-1 text-[11px] text-muted-foreground">
                        <span>Release Passport:</span>
                        <span className="rounded border border-border/70 bg-muted/40 px-1.5 py-0.5 font-mono text-[10px]">
                          {String(passport?.passport_id ?? '')}
                        </span>
                      </div>
                    )}
                  </div>
                ),
              },
              {
                key: 'timeline-tests',
                label: 'Timeline',
                children: <ExecutionTimelinePanel assessmentId={assessmentId} events={events} />,
              },
              {
                key: 'workflow',
                label: 'Pipeline',
                children: (
                  <div className="space-y-3">
                    <WorkflowArchitectureGraph
                      plan={snapshot.plan}
                      overallStatus={snapshot.status}
                      selectedNodeId={selectedNodeId}
                      onSelectNode={(nodeId) => setSelectedNodeId((prev) => (prev === nodeId ? null : nodeId))}
                    />
                    <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                      <span>Click a stage to inspect its checks and logs.</span>
                      {selectedNodeId && (
                        <button
                          type="button"
                          className="text-primary hover:underline"
                          onClick={() => setSelectedNodeId(null)}
                        >
                          Clear selection
                        </button>
                      )}
                    </div>
                    <Progress
                      percent={snapshot.progress}
                      status={snapshot.status === 'failed' ? 'exception' : snapshot.status === 'completed' ? 'success' : 'active'}
                    />
                    {selectedNodeId && (
                      <NodeInspectorPanel
                        assessmentId={assessmentId}
                        selectedNodeId={selectedNodeId}
                        snapshot={snapshot}
                        events={events}
                        onClose={() => setSelectedNodeId(null)}
                      />
                    )}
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
            defaultActiveKey={liveAppUrl && showLiveAppTab ? 'live-app' : 'exec-logs'}
            items={[
              ...(showLiveAppTab
                ? [
                    {
                      key: 'live-app',
                label: (
                  <span className="inline-flex items-center gap-1">
                    <Monitor className="h-3.5 w-3.5" />
                    <span>Live App &amp; UI</span>
                  </span>
                ),
                children: (
                  <div className="space-y-2.5 h-[410px] overflow-y-auto pr-1">
                    <div className="flex items-center justify-between gap-2 rounded border bg-muted/30 px-2.5 py-1.5 text-xs">
                      <span className="truncate font-mono text-[11px]">
                        {liveAppUrl ? liveAppUrl : sandbox?.status === 'building' || sandbox?.status === 'starting' ? `Sandbox: ${sandbox.status}…` : 'App not running yet'}
                      </span>
                      {liveAppUrl && (
                        <Space size="small">
                          <Button size="small" icon={<RotateCw className="h-3 w-3" />} onClick={() => setPreviewNonce((n) => n + 1)} />
                          <a href={liveAppUrl} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-[11px] text-primary hover:underline">
                            Open <ExternalLink className="h-3 w-3" />
                          </a>
                        </Space>
                      )}
                    </div>

                    {liveAppUrl ? (
                      <iframe
                        key={`${liveAppUrl}-${previewNonce}`}
                        src={liveAppUrl}
                        title="Live Application Preview"
                        className="h-[240px] w-full rounded border bg-white"
                        sandbox="allow-scripts allow-same-origin allow-forms"
                      />
                    ) : noAppReason || uploadProblems ? (
                      <div className="space-y-2 rounded border border-dashed p-3">
                        <p className="text-xs font-semibold text-foreground">No app preview · {noAppReason ?? 'there is a problem with the upload'}</p>
                        {productData?.sourceIssues?.length ? <UploadProblemList issues={productData.sourceIssues} /> : null}
                        {productData && uploadProblems && (
                          <ExplanationBox productId={productId} explanation={productData.intakeExplanation ?? null} subject="intake" />
                        )}
                      </div>
                    ) : (
                      <div className="flex h-[140px] items-center justify-center rounded border border-dashed text-xs text-muted-foreground">
                        {sandbox?.status === 'failed'
                          ? 'Sandbox build failed — see Sandbox Logs.'
                          : sandbox?.status === 'building' || sandbox?.status === 'starting'
                            ? 'Building and starting the app…'
                            : !sandbox?.available
                              ? "Docker is not available, so the app can't be started."
                              : 'The app has not been started. Start it from the Sandbox card, or set a Live URL.'}
                      </div>
                    )}

                    {uiRuns.length > 0 && (
                      <div className="space-y-2 border-t pt-2">
                        <div className="text-xs font-semibold text-foreground">Live UI Testing Progress</div>
                        {uiRuns.map((ur) => (
                          <div key={ur.runId} className="space-y-1.5 rounded border bg-background p-2 text-xs">
                            <div className="flex items-center justify-between">
                              <span className="font-medium uppercase">{ur.tool}</span>
                              <StatusTag status={ur.status} label={ur.status} />
                            </div>
                            {ur.statusDetail && <div className="text-[11px] text-muted-foreground">{ur.statusDetail}</div>}
                            {ur.screenshots && ur.screenshots.length > 0 && (
                              <div className="grid grid-cols-2 gap-1.5 pt-1">
                                {ur.screenshots.map((sc) => (
                                  <a key={sc.name} href={sc.url} target="_blank" rel="noreferrer noopener" className="block overflow-hidden rounded border">
                                    <img src={sc.url} alt={sc.label} className="h-20 w-full object-cover" />
                                    <div className="truncate bg-muted/40 px-1.5 py-0.5 text-[10px]">{sc.label}</div>
                                  </a>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ),
              },
                  ]
                : []),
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
                          : sandboxLogs.data ||
                            (noAppReason
                              ? `No sandbox for this product: ${noAppReason}.`
                              : 'No sandbox output yet: the app has not been built.')}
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
