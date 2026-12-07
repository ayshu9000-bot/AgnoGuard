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
import { Check, Download, ExternalLink, FileText, Monitor, Pause, Play, RotateCw, ShieldAlert, Smartphone, Square, Terminal, X } from 'lucide-react';
import { endpoints } from '@/api/endpoints';
import { apiRequest, apiUrl } from '@/api/client';
import { describeError } from '@/api/errors';
import { useAssessmentReport, useProduct, useRebuildReport, useRole, useSandboxLogs } from '@/api/queries';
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
  const reportQuery = useAssessmentReport(assessmentId);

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

  const sandboxLogs = useSandboxLogs(productId, true, 'all');
  const frontendAppLogs = useSandboxLogs(productId, true, 'frontend');
  const backendAppLogs = useSandboxLogs(productId, true, 'backend');
  const productData = useProduct(productId).data;
  const sandbox = productData?.sandbox;
  const liveAppUrl = productData?.target?.url || (sandbox?.status === 'running' ? sandbox.url : null);
  // Why no app will appear, when that is already known: nothing to build, or a problem with the upload.
  const noAppReason = sandbox && !sandbox.needed ? sandbox.detail ?? 'No app to run' : null;
  const uploadProblems = productData && hasUploadProblems(productData);
  const [previewNonce, setPreviewNonce] = useState(0);
  const appType = productData?.discovery?.applicationType ?? '';
  const isMobileApp =
    Boolean(productData?.discovery?.hybrid) ||
    appType === 'mobile-app' ||
    appType === 'mobile-artifact' ||
    /mobile|ios|android|capacitor|ionic|react.?native|flutter/i.test(productData?.productType ?? '');
  const [allToolRuns, setAllToolRuns] = useState<Array<{
    runId: string;
    capability: string;
    tool: string;
    status: string;
    statusDetail: string | null;
    screenshots?: Array<{ name: string; label: string; url: string }>;
  }>>([]);
  const [allToolTests, setAllToolTests] = useState<Array<{
    capability: string;
    code?: string | null;
    name: string;
    status: string;
  }>>([]);
  const uiRuns = useMemo(() => allToolRuns.filter((r) => r.capability === 'ui'), [allToolRuns]);

  const [frontendProcessLog, setFrontendProcessLog] = useState('');
  const [backendProcessLog, setBackendProcessLog] = useState('');

  const loadProcessLogs = () => {
    void Promise.all([
      apiRequest<{ content: string }>(endpoints.systemProcessLogs('frontend')).then((r) => setFrontendProcessLog(r.content || '')).catch(() => {}),
      apiRequest<{ content: string }>(endpoints.systemProcessLogs('backend')).then((r) => setBackendProcessLog(r.content || '')).catch(() => {}),
    ]);
  };

  useEffect(() => {
    loadProcessLogs();
    const t = window.setInterval(loadProcessLogs, 5000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    let active = true;
    apiRequest<{
      items: Array<{ runId: string; capability: string; tool: string; status: string; statusDetail: string | null; screenshots?: Array<{ name: string; label: string; url: string }> }>;
      tests?: Array<{ capability: string; code?: string | null; name: string; status: string }>;
    }>(
      endpoints.assessmentToolLogs(assessmentId),
    )
      .then((res) => {
        if (!active) return;
        setAllToolRuns(res.items ?? []);
        setAllToolTests(res.tests ?? []);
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

  const effectiveStatus = useMemo(() => {
    if (snapshot && snapshot.status && snapshot.status !== 'unknown') return snapshot.status;
    if (reportQuery.data?.verdict === 'fail') return 'failed';
    const asmStatus = productData?.assessment?.status;
    if (asmStatus === 'complete') return 'completed';
    if (asmStatus === 'preparing') return 'queued';
    if (asmStatus === 'needs-action') return 'paused';
    return asmStatus ?? snapshot?.status ?? 'unknown';
  }, [snapshot, productData?.assessment?.status, reportQuery.data?.verdict]);

  const effectivePlan = useMemo(() => {
    if (snapshot?.plan?.tasks && snapshot.plan.tasks.length > 0) return snapshot.plan;
    const checks = productData?.assessment?.checks ?? [];
    if (checks.length === 0) return snapshot?.plan;
    const normStatus = (s: string) => (s === 'done' ? 'completed' : s === 'waiting' ? 'planned' : s);
    const statusFromTests = (cap: string, codePrefix: string | null, fallback: string) => {
      const matching = allToolTests.filter(
        (t) => t.capability === cap && (!codePrefix || (t.code ?? '').toUpperCase().startsWith(codePrefix) || t.name.toLowerCase().includes(codePrefix.replace('SEC-', '').toLowerCase())),
      );
      if (matching.some((t) => t.status === 'error' || t.status === 'failed')) return 'failed';
      if (matching.some((t) => t.status === 'blocked' || t.status === 'inconclusive')) return 'blocked';
      return fallback;
    };
    const tasks: NonNullable<typeof snapshot>['plan']['tasks'] = [];

    for (const c of checks) {
      const st = normStatus(c.status);
      if (c.key === 'security') {
        const scanners = [
          { id: 'sec-gitleaks', title: 'Secrets Scan (Gitleaks)', agent: 'security-lead', tool: 'gitleaks', code: 'SEC-GITLEAKS' },
          { id: 'sec-semgrep', title: 'Code SAST (Semgrep)', agent: 'security-lead', tool: 'semgrep', code: 'SEC-SEMGREP' },
          { id: 'sec-osv', title: 'Dependency SCA (OSV)', agent: 'security-lead', tool: 'osv-scanner', code: 'SEC-OSV' },
          { id: 'sec-trivy', title: 'Config & Vuln (Trivy)', agent: 'security-lead', tool: 'trivy', code: 'SEC-TRIVY' },
        ];
        if (isMobileApp) {
          scanners.unshift({ id: 'sec-mobile', title: 'Mobile Manifest Audit', agent: 'mobile-security', tool: 'mobile-security', code: 'SEC-MOBILE' });
        }
        for (const sc of scanners) {
          tasks.push({
            taskId: sc.id,
            title: sc.title,
            domain: 'security',
            agentId: sc.agent,
            agentName: sc.agent,
            organization: 'security',
            tools: [sc.tool],
            status: st === 'running' || st === 'planned' ? st : statusFromTests('security', sc.code, st),
            parallelGroup: 1,
            dependsOn: [],
            requiresApproval: false,
            eligible: true,
          });
        }
      } else {
        const meta =
          c.key === 'deployment'
            ? { agent: 'devops-lead', org: 'devops', tool: 'deployment' }
            : c.key === 'ui' && isMobileApp
              ? { agent: 'mobile-ui', org: 'qa', tool: 'maestro' }
              : { agent: 'qa-lead', org: 'qa', tool: c.key };
        const toolRun = allToolRuns.find((r) => r.capability === c.key);
        tasks.push({
          taskId: `check-${c.key}`,
          title: c.label,
          domain: meta.org,
          agentId: meta.agent,
          agentName: meta.agent,
          organization: meta.org,
          tools: toolRun?.tool ? [toolRun.tool] : [meta.tool],
          status: st === 'running' || st === 'planned' ? st : statusFromTests(c.key, null, st),
          parallelGroup: 1,
          dependsOn: [],
          requiresApproval: false,
          eligible: true,
        });
      }
    }

    const reportStatus = reportQuery.data?.status;
    const verdict = reportQuery.data?.verdict;
    const gateStatus =
      verdict === 'fail'
        ? 'failed'
        : verdict === 'inconclusive'
          ? 'blocked'
          : reportStatus === 'done'
            ? 'completed'
            : reportStatus === 'failed'
              ? 'failed'
              : reportStatus === 'building' || reportStatus === 'queued'
                ? 'running'
                : effectiveStatus === 'completed'
                  ? 'completed'
                  : 'planned';

    tasks.push({
      taskId: 'gate-policy',
      title: 'Evidence & Policy Gate',
      domain: 'security',
      agentId: 'policy-engine',
      agentName: 'policy-engine',
      organization: 'governance',
      tools: ['evidence-auditor', 'policy-engine'],
      status: gateStatus,
      parallelGroup: 2,
      dependsOn: tasks.map((t) => t.taskId),
      requiresApproval: false,
      eligible: true,
    });

    if (snapshot?.plan) {
      return { ...snapshot.plan, tasks };
    }
    return {
      taskPrompt: 'Assessment pipeline',
      domains: ['security', 'qa', 'devops'],
      needsApproval: false,
      applicationProfile: {},
      selectedAgents: [],
      reasoning: 'Derived from active assessment checks',
      parallelGroups: [],
      missingPrerequisites: [],
      tasks,
    };
  }, [snapshot?.plan, productData?.assessment?.checks, allToolRuns, allToolTests, isMobileApp, reportQuery.data?.status, reportQuery.data?.verdict, effectiveStatus]);

  if (loading) return <Card loading size="small" />;
  if (err || !snapshot) {
    return <Alert type="error" message="Unable to load live execution" description={err ?? 'Not found'} showIcon />;
  }

  const durationMs =
    snapshot.finishedAt && snapshot.startedAt
      ? Math.max(0, new Date(snapshot.finishedAt).getTime() - new Date(snapshot.startedAt).getTime())
      : Math.max(0, Date.now() - new Date(snapshot.startedAt).getTime());

  const isActive = effectiveStatus === 'queued' || effectiveStatus === 'running' || effectiveStatus === 'paused';
  const findings = (snapshot.results?.findings ?? []) as Array<Record<string, unknown>>;
  const passport = snapshot.results?.releasePassport as Record<string, unknown> | undefined;
  const planDomains = (snapshot.plan?.domains ?? []) as string[];
  const showLiveAppTab = Boolean(liveAppUrl) || planDomains.length === 0 || planDomains.includes('qa');

  return (
    <Row gutter={[16, 16]}>
      {/* LEFT / MAIN: Workflow Architecture, Approval Gate & Execution Details */}
      <Col xs={24} xl={14}>
        <Card
          size="small"
          className="min-h-[530px]"
          title={
            <div className="flex items-center gap-3">
              <span className="font-semibold text-sm tracking-tight text-foreground">Workflow &amp; Execution</span>
              <div className="inline-flex items-center gap-2 rounded-full border border-border/80 bg-muted/40 px-2.5 py-0.5 text-xs font-medium">
                <span
                  className={`h-2 w-2 rounded-full ${
                    snapshot.status === 'completed' || effectiveStatus === 'completed'
                      ? 'bg-emerald-500'
                      : effectiveStatus === 'running'
                        ? 'bg-blue-500 animate-pulse'
                        : effectiveStatus === 'paused'
                          ? 'bg-amber-500'
                          : effectiveStatus === 'failed'
                            ? 'bg-rose-500'
                            : 'bg-slate-400'
                  }`}
                />
                <span className="font-medium capitalize text-foreground">{effectiveStatus}</span>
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
                Passed: <strong className="text-emerald-600 dark:text-emerald-400">{allToolTests.filter((t) => t.status === 'passed').length}</strong>
              </span>
              <span>
                Failed: <strong className="text-rose-600 dark:text-rose-400">{allToolTests.filter((t) => t.status === 'failed').length || findings.length}</strong>
              </span>
              <span>
                Errors: <strong className="text-amber-600 dark:text-amber-400">{allToolTests.filter((t) => t.status === 'error' || t.status === 'blocked').length}</strong>
              </span>
              <span>
                Duration: <strong className="text-foreground">{formatDuration(durationMs)}</strong>
              </span>
              {snapshot.status === 'completed' && (() => {
                const rep = reportQuery.data;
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
                    onClick={() =>
                      rebuildReport.mutate(assessmentId, {
                        onSuccess: () => void reportQuery.refetch(),
                        onError: (e) => toast.error('Report failed', describeError(e).message),
                      })
                    }
                  >
                    {repBuilding ? 'Building Report…' : rep?.status === 'failed' ? 'Report failed · try again' : 'Generate Report'}
                  </Button>
                );
              })()}
            </div>
          </div>

          {/* Live 6-Phase Pipeline Strip */}
          {(() => {
            const repDone = reportQuery.data?.status === 'done';
            const anyRunning = isActive || allToolRuns.some((r) => r.status === 'running' || r.status === 'queued');
            const hasTests = allToolTests.length > 0;
            const phases = [
              { key: 'recon', label: 'Recon', state: productData?.status === 'ready' ? 'done' : 'active' },
              { key: 'discovery', label: 'Discovery', state: productData?.discovery ? 'done' : anyRunning ? 'active' : 'pending' },
              { key: 'strategy', label: 'Strategy', state: allToolRuns.length > 0 || repDone ? 'done' : anyRunning ? 'active' : 'pending' },
              { key: 'exploit', label: 'Exploit / Run', state: hasTests && !anyRunning ? 'done' : anyRunning ? 'active' : 'pending' },
              { key: 'validate', label: 'Validate', state: repDone ? 'done' : hasTests ? 'active' : 'pending' },
              { key: 'report', label: 'Report', state: repDone ? 'done' : reportQuery.data?.status === 'building' ? 'active' : 'pending' },
            ] as const;
            return (
              <div className="mb-3 grid grid-cols-3 gap-1.5 sm:grid-cols-6">
                {phases.map((ph, idx) => (
                  <div
                    key={ph.key}
                    className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-medium ${
                      ph.state === 'done'
                        ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                        : ph.state === 'active'
                          ? 'border-blue-500/50 bg-blue-500/10 text-blue-700 dark:text-blue-300'
                          : 'border-border/60 bg-muted/20 text-muted-foreground'
                    }`}
                  >
                    <span className="opacity-60">{idx + 1}.</span>
                    <span className="truncate">{ph.label}</span>
                  </div>
                ))}
              </div>
            );
          })()}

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
                      plan={effectivePlan}
                      overallStatus={effectiveStatus}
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
      <Col xs={24} xl={10}>
        <Card
          size="small"
          className="min-h-[680px] flex flex-col"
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
                  <span className="inline-flex items-center gap-1.5">
                    {isMobileApp ? <Smartphone className="h-3.5 w-3.5" /> : <Monitor className="h-3.5 w-3.5" />}
                    <span>{isMobileApp ? 'Live Mobile App' : 'Live Web App'}</span>
                  </span>
                ),
                children: (
                  <div className="space-y-3 pr-1">
                    <div className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/30 px-3 py-1.5 text-xs">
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
                      isMobileApp ? (
                        <div className="flex justify-center py-3 [perspective:1400px]">
                          {/* Modern 3D Titanium Smartphone Chassis */}
                          <div className="relative w-[326px] rounded-[44px] bg-gradient-to-b from-slate-600 via-slate-800 to-slate-900 p-[3px] shadow-[0_28px_65px_-14px_rgba(0,0,0,0.65),0_0_0_1px_rgba(255,255,255,0.12)] transition-transform duration-300">
                            {/* Hardware Side Buttons */}
                            <span aria-hidden className="absolute -left-[4px] top-24 h-7 w-[3px] rounded-l bg-slate-600" />
                            <span aria-hidden className="absolute -left-[4px] top-36 h-12 w-[3px] rounded-l bg-slate-600" />
                            <span aria-hidden className="absolute -left-[4px] top-52 h-12 w-[3px] rounded-l bg-slate-600" />
                            <span aria-hidden className="absolute -right-[4px] top-36 h-16 w-[3px] rounded-r bg-slate-600" />

                            {/* Inner Obsidian Bezel */}
                            <div className="relative rounded-[41px] bg-[#090B10] p-2.5 shadow-inner">
                              {/* Dynamic Island & Camera Lens */}
                              <div className="mx-auto mb-2 flex h-5 w-28 items-center justify-between rounded-full bg-black px-3 ring-1 ring-white/10">
                                <span className="h-1.5 w-1.5 rounded-full bg-indigo-400/50 ring-1 ring-indigo-300/30" />
                                <span className="h-1 w-10 rounded-full bg-slate-800" />
                                <span className="h-2 w-2 rounded-full bg-slate-900 ring-1 ring-slate-700" />
                              </div>

                              {/* Full-View Portrait Screen */}
                              <div className="relative overflow-hidden rounded-[28px] border border-white/10 bg-white">
                                <iframe
                                  key={`${liveAppUrl}-${previewNonce}`}
                                  src={liveAppUrl}
                                  title="Live Mobile Application Preview"
                                  className="h-[560px] w-full bg-white"
                                  sandbox="allow-scripts allow-same-origin allow-forms"
                                />
                              </div>

                              {/* Bottom Home Indicator */}
                              <div className="mx-auto mt-2.5 h-1 w-28 rounded-full bg-white/35" />
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div className="overflow-hidden rounded-xl border border-border bg-card shadow-card">
                          <div className="flex items-center gap-2 border-b border-border bg-muted/60 px-3 py-1.5">
                            <div className="flex items-center gap-1.5">
                              <span className="h-2.5 w-2.5 rounded-full bg-rose-400/80" />
                              <span className="h-2.5 w-2.5 rounded-full bg-amber-400/80" />
                              <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/80" />
                            </div>
                            <div className="ml-2 flex-1 truncate rounded bg-background/80 px-2.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                              {liveAppUrl}
                            </div>
                          </div>
                          <iframe
                            key={`${liveAppUrl}-${previewNonce}`}
                            src={liveAppUrl}
                            title="Live Web Application Preview"
                            className="h-[440px] w-full bg-white"
                            sandbox="allow-scripts allow-same-origin allow-forms"
                          />
                        </div>
                      )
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
                key: 'testing-logs',
                label: `Testing Logs (${allToolRuns.length + findings.length})`,
                children: (
                  <div className="space-y-3 h-[420px] overflow-y-auto pr-1">
                    {/* Where testing is & where it goes */}
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
                        Where Testing Is &amp; Where It Goes
                      </div>
                      {allToolRuns.length === 0 ? (
                        <div className="rounded-lg border border-dashed p-3 text-xs text-muted-foreground">
                          No testing runs started yet.
                        </div>
                      ) : (
                        <div className="space-y-2">
                          {allToolRuns.map((tr) => (
                            <div key={tr.runId} className="space-y-1 rounded-lg border border-border bg-muted/20 p-2.5 text-xs">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-semibold uppercase text-foreground">
                                  {tr.capability} · {tr.tool}
                                </span>
                                <StatusTag status={tr.status} label={tr.status} />
                              </div>
                              {tr.statusDetail && (
                                <div className="text-[11px] text-muted-foreground">{tr.statusDetail}</div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* What it found */}
                    <div className="space-y-1.5 border-t border-border pt-2.5">
                      <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
                        What It Found ({findings.length})
                      </div>
                      {findings.length === 0 ? (
                        <div className="rounded-lg border border-dashed p-3 text-xs text-muted-foreground">
                          No findings reported yet.
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          {findings.map((f, idx) => (
                            <div key={idx} className="flex items-start justify-between gap-2 rounded-lg border border-border bg-card p-2 text-xs">
                              <div className="min-w-0">
                                <div className="font-medium text-foreground">{String(f.title ?? f.message ?? 'Finding')}</div>
                                {Boolean(f.target || f.path) && (
                                  <div className="truncate font-mono text-[10.5px] text-muted-foreground">
                                    {String(f.target ?? f.path)}
                                  </div>
                                )}
                              </div>
                              {Boolean(f.severity) && <StatusTag status={String(f.severity)} label={String(f.severity)} />}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Live testing trail */}
                    <div className="space-y-1.5 border-t border-border pt-2.5">
                      <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
                        Testing Trail
                      </div>
                      <div className="max-h-48 overflow-y-auto rounded-lg border bg-muted/20 p-2 font-mono text-[11px] space-y-1">
                        {events.filter((ev) => /test|ui|api|security|finding|stage|tool|node/i.test(ev.eventType)).length === 0 ? (
                          <span className="text-muted-foreground">Waiting for testing events…</span>
                        ) : (
                          events
                            .filter((ev) => /test|ui|api|security|finding|stage|tool|node/i.test(ev.eventType))
                            .map((ev) => (
                              <div key={ev.seq} className="border-b border-border/40 pb-1 last:border-0">
                                <span className="text-muted-foreground">{new Date(ev.timestamp).toLocaleTimeString()} </span>
                                <span className="font-semibold text-foreground">{ev.eventType}</span>
                                {ev.agentId && <span className="text-primary"> [{formatAgentName(ev.agentId)}]</span>}
                                {Object.keys(ev.details ?? {}).length > 0 && (
                                  <div className="text-muted-foreground break-all">{JSON.stringify(ev.details)}</div>
                                )}
                              </div>
                            ))
                        )}
                      </div>
                    </div>
                  </div>
                ),
              },
              {
                key: 'frontend-logs',
                label: 'Frontend Logs',
                children: (
                  <div className="space-y-2">
                    <div className="flex justify-end">
                      <Button size="small" icon={<RotateCw className="h-3 w-3" />} onClick={() => { loadProcessLogs(); void frontendAppLogs.refetch(); }}>
                        Refresh Frontend Logs
                      </Button>
                    </div>
                    <pre className="h-[460px] overflow-auto rounded-lg border bg-muted/20 p-2.5 font-mono text-[11px] whitespace-pre-wrap break-words">
                      {[frontendAppLogs.data, frontendProcessLog].filter(Boolean).join('\n\n') || 'No frontend logs available yet.'}
                    </pre>
                  </div>
                ),
              },
              {
                key: 'backend-logs',
                label: 'Backend Logs',
                children: (
                  <div className="space-y-2">
                    {sandbox?.status === 'failed' && (
                      <ExplanationBox productId={productId} explanation={sandbox.explanation ?? null} />
                    )}
                    <div className="flex justify-end">
                      <Button size="small" icon={<RotateCw className="h-3 w-3" />} onClick={() => { loadProcessLogs(); void backendAppLogs.refetch(); }}>
                        Refresh Backend Logs
                      </Button>
                    </div>
                    <pre className="h-[460px] overflow-auto rounded-lg border bg-muted/20 p-2.5 font-mono text-[11px] whitespace-pre-wrap break-words">
                      {[backendAppLogs.data, backendProcessLog].filter(Boolean).join('\n\n') || 'No backend logs available yet.'}
                    </pre>
                  </div>
                ),
              },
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
