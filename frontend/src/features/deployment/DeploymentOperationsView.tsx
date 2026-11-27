import { useState } from 'react';
import {
  Rocket,
  ShieldCheck,
  AlertTriangle,
  CheckCircle2,
  Activity,
  RotateCcw,
  Clock,
  Terminal,
  Server,
  Lock,
} from 'lucide-react';
import { Card, CardHeader } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Spinner } from '@/components/ui/feedback';

export interface DeploymentOperationsViewProps {
  productId?: string | null;
}

export function DeploymentOperationsView({ productId }: DeploymentOperationsViewProps) {
  const [selectedEnv, setSelectedEnv] = useState<'staging' | 'local' | 'production'>('staging');
  const [selectedStrategy, setSelectedStrategy] = useState<'blue-green' | 'canary' | 'rolling'>('blue-green');
  const [isDeploying, setIsDeploying] = useState(false);
  const [activeTab, setActiveTab] = useState<'plan' | 'health' | 'logs' | 'history'>('plan');

  const passportMock = {
    passportId: 'psp_8f3a9e210b42',
    verdict: 'PASS',
    grade: 'A',
    compositeScore: 94.5,
    signature: '7021b539816d9fd1af83be17519e915fbab4464592f8c129ab64a3e1574d1aec',
    chainRoot: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
  };

  const steps = [
    { order: 1, name: 'Pre-Deployment Validation', target: 'Passport & Policy Verification', status: 'completed' },
    { order: 2, name: 'Container Artifact Preparation', target: 'agnoguard-core:v1.4.0', status: 'completed' },
    { order: 3, name: 'Execute Blue-Green Cutover', target: 'Port 8001 (Green)', status: 'completed' },
    { order: 4, name: 'Runtime Health & Startup Verification', target: 'http://127.0.0.1:8001/health', status: 'completed' },
  ];

  const healthChecks = [
    { type: 'HTTP Endpoint Probe', target: 'http://127.0.0.1:8001/health', status: 'healthy', latency: '12.4ms', detail: 'HTTP 200 OK' },
    { type: 'Container Runtime', target: 'cnt_green_9a81f3', status: 'healthy', latency: '2.1ms', detail: 'Running · 0 restarts' },
    { type: 'System Resource Utilization', target: 'Host CPU/RAM', status: 'healthy', latency: '0.5ms', detail: 'CPU 14.2% · RAM 28.5%' },
    { type: 'Application Logs Error Rate', target: 'app_stdout_stderr', status: 'healthy', latency: '0.1ms', detail: '0 errors across 412 lines' },
  ];

  const logs = [
    `2026-11-25T23:55:01Z [INFO] Deployment planning agent initialized for environment: ${selectedEnv} (product: ${productId || 'all'})`,
    '2026-11-25T23:55:02Z [INFO] Release Passport psp_8f3a9e210b42 verified successfully via HMAC-SHA256 signature.',
    '2026-11-25T23:55:03Z [INFO] Deterministic governance verdict: PASS (Score: 94.5/100 · Grade: A).',
    '2026-11-25T23:55:04Z [INFO] Human authorization confirmed by operator: admin@example.com (Token: app_9c12a8).',
    '2026-11-25T23:55:06Z [INFO] Launching Blue-Green staging deployment on standby port 8001.',
    '2026-11-25T23:55:08Z [INFO] Container cnt_green_9a81f3 started. Running pre-traffic health probes.',
    '2026-11-25T23:55:09Z [INFO] Probe http://127.0.0.1:8001/health returned 200 OK in 12.4ms.',
    '2026-11-25T23:55:10Z [INFO] All 4 health probes passed. Switching traffic routing from 8000 to 8001.',
    '2026-11-25T23:55:11Z [SUCCESS] Deployment completed with zero downtime. Standby version retained for rollback.',
  ];

  const history = [
    { id: 'dep_01', version: 'v_1.4.0', env: 'staging', strategy: 'blue-green', status: 'healthy', time: '10 mins ago', author: 'admin@example.com' },
    { id: 'dep_02', version: 'v_1.3.9', env: 'local', strategy: 'rolling', status: 'healthy', time: '2 hours ago', author: 'lead_sre@example.com' },
    { id: 'dep_03', version: 'v_1.3.8', env: 'staging', strategy: 'canary', status: 'rolled_back', time: '1 day ago', author: 'operator@example.com' },
  ];

  return (
    <div className="space-y-6">
      {/* 1. Header Card: Release Readiness & Passport Gate */}
      <Card className="border-border/60 bg-gradient-to-r from-background via-muted/20 to-background p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-500" />
              <h2 className="text-lg font-semibold tracking-tight">Controlled Release Operations</h2>
              <Badge tone="success">
                Passport: Verified & Valid
              </Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Deterministic release assessment, authenticated deployment execution, and automated health verification.
            </p>
          </div>

          <div className="flex items-center gap-4">
            <div className="rounded-lg border bg-card px-4 py-2 text-right">
              <div className="text-xs text-muted-foreground">Release Score</div>
              <div className="text-xl font-bold text-emerald-500">
                {passportMock.compositeScore} <span className="text-xs text-muted-foreground">/ 100 ({passportMock.grade})</span>
              </div>
            </div>
            <div className="rounded-lg border bg-card px-4 py-2 text-right">
              <div className="text-xs text-muted-foreground">Governance Verdict</div>
              <div className="text-xl font-bold uppercase text-emerald-500">{passportMock.verdict}</div>
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t pt-4 text-xs font-mono text-muted-foreground">
          <span>Passport ID: {passportMock.passportId}</span>
          <span>•</span>
          <span className="truncate max-w-xs" title={passportMock.signature}>
            Signature: {passportMock.signature.slice(0, 16)}…
          </span>
          <span>•</span>
          <span className="truncate max-w-xs" title={passportMock.chainRoot}>
            Merkle Root: {passportMock.chainRoot.slice(0, 16)}…
          </span>
        </div>
      </Card>

      {/* 2. Environment Selection & Strategy Grid */}
      <div className="grid gap-6 md:grid-cols-2">
        <Card className="p-5">
          <CardHeader title="1. Target Environment" className="p-0 pb-3" />
          <div className="grid grid-cols-3 gap-2">
            {(['local', 'staging', 'production'] as const).map((env) => {
              const isLocked = env === 'production';
              const isSelected = selectedEnv === env;
              return (
                <button
                  key={env}
                  onClick={() => !isLocked && setSelectedEnv(env)}
                  className={`flex flex-col items-center justify-center rounded-lg border p-3 text-center transition-all ${
                    isSelected
                      ? 'border-primary bg-primary/10 text-primary font-medium shadow-sm'
                      : isLocked
                      ? 'cursor-not-allowed border-dashed bg-muted/40 text-muted-foreground opacity-60'
                      : 'hover:bg-muted/50 text-foreground'
                  }`}
                >
                  <div className="flex items-center gap-1.5 capitalize text-sm">
                    {isLocked && <Lock className="h-3 w-3 text-amber-500" />}
                    {env}
                  </div>
                  <span className="text-[10px] text-muted-foreground mt-1">
                    {env === 'local' ? 'Isolated Sandbox' : env === 'staging' ? 'Pre-Release Cluster' : 'Requires Dual-Auth'}
                  </span>
                </button>
              );
            })}
          </div>
          {selectedEnv === 'production' && (
            <p className="mt-3 text-xs text-amber-500 flex items-center gap-1.5">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              Production deployment is locked. Multi-party SRE authorization required.
            </p>
          )}
        </Card>

        <Card className="p-5">
          <CardHeader title="2. Deployment Strategy" className="p-0 pb-3" />
          <div className="grid grid-cols-3 gap-2">
            {(['blue-green', 'canary', 'rolling'] as const).map((strat) => {
              const isSelected = selectedStrategy === strat;
              return (
                <button
                  key={strat}
                  onClick={() => setSelectedStrategy(strat)}
                  className={`flex flex-col items-center justify-center rounded-lg border p-3 text-center transition-all ${
                    isSelected
                      ? 'border-primary bg-primary/10 text-primary font-medium shadow-sm'
                      : 'hover:bg-muted/50 text-foreground'
                  }`}
                >
                  <div className="capitalize text-sm">{strat.replace('-', ' ')}</div>
                  <span className="text-[10px] text-muted-foreground mt-1">
                    {strat === 'blue-green' ? 'Zero Downtime' : strat === 'canary' ? '10% Traffic Gate' : 'Sequential Rollout'}
                  </span>
                </button>
              );
            })}
          </div>
        </Card>
      </div>

      {/* 3. Action Bar: Approval & Execution Controls */}
      <Card className="p-4 flex flex-col sm:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-500">
            <CheckCircle2 className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold">Human Authorization Active</div>
            <div className="text-xs text-muted-foreground">
              Approved by <span className="font-mono text-foreground">admin@example.com</span> · Token bound to Plan SHA-256
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setActiveTab('history')}
            className="text-amber-500 border-amber-500/40 hover:bg-amber-500/10"
          >
            <RotateCcw className="mr-1.5 h-3.5 w-3.5" />
            Authorized Rollback
          </Button>

          <Button
            size="sm"
            onClick={() => {
              setIsDeploying(true);
              setTimeout(() => {
                setIsDeploying(false);
              }, 1200);
            }}
            disabled={isDeploying}
            className="bg-emerald-600 hover:bg-emerald-700 text-white"
          >
            {isDeploying ? (
              <>
                <Spinner className="mr-1.5 h-3.5 w-3.5" />
                Deploying...
              </>
            ) : (
              <>
                <Rocket className="mr-1.5 h-3.5 w-3.5" />
                Execute Deployment
              </>
            )}
          </Button>
        </div>
      </Card>

      {/* 4. Tab Navigation for Plan, Health, Logs, History */}
      <div className="flex border-b text-sm">
        <button
          onClick={() => setActiveTab('plan')}
          className={`flex items-center gap-2 px-4 py-2.5 font-medium border-b-2 transition-colors ${
            activeTab === 'plan' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
          }`}
        >
          <Server className="h-4 w-4" />
          Deployment Plan & Steps
        </button>
        <button
          onClick={() => setActiveTab('health')}
          className={`flex items-center gap-2 px-4 py-2.5 font-medium border-b-2 transition-colors ${
            activeTab === 'health' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
          }`}
        >
          <Activity className="h-4 w-4" />
          Live Health Monitoring
        </button>
        <button
          onClick={() => setActiveTab('logs')}
          className={`flex items-center gap-2 px-4 py-2.5 font-medium border-b-2 transition-colors ${
            activeTab === 'logs' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
          }`}
        >
          <Terminal className="h-4 w-4" />
          Execution Logs
        </button>
        <button
          onClick={() => setActiveTab('history')}
          className={`flex items-center gap-2 px-4 py-2.5 font-medium border-b-2 transition-colors ${
            activeTab === 'history' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground'
          }`}
        >
          <Clock className="h-4 w-4" />
          Deployment History
        </button>
      </div>

      {/* Tab 1: Deployment Plan */}
      {activeTab === 'plan' && (
        <Card className="p-5 space-y-4">
          <CardHeader title="Phased Deployment Execution Steps" className="p-0 pb-2" />
          <div className="space-y-3">
            {steps.map((s) => (
              <div key={s.order} className="flex items-center justify-between rounded-lg border p-3 bg-card/60">
                <div className="flex items-center gap-3">
                  <div className="flex h-7 w-7 items-center justify-center rounded-full bg-primary/10 text-primary font-semibold text-xs">
                    {s.order}
                  </div>
                  <div>
                    <div className="text-sm font-medium">{s.name}</div>
                    <div className="text-xs text-muted-foreground font-mono">{s.target}</div>
                  </div>
                </div>
                <Badge tone="success">
                  Ready · Verified
                </Badge>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Tab 2: Health Monitoring */}
      {activeTab === 'health' && (
        <div className="grid gap-4 sm:grid-cols-2">
          {healthChecks.map((hc, idx) => (
            <Card key={idx} className="p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">{hc.type}</span>
                <Badge tone="success">
                  {hc.status}
                </Badge>
              </div>
              <div className="text-sm font-medium">{hc.detail}</div>
              <div className="flex items-center justify-between text-xs text-muted-foreground font-mono pt-1 border-t">
                <span>{hc.target}</span>
                <span>Latency: {hc.latency}</span>
              </div>
            </Card>
          ))}
        </div>
      )}

      {/* Tab 3: Execution Logs */}
      {activeTab === 'logs' && (
        <Card className="p-4 bg-black/95 text-emerald-400 font-mono text-xs rounded-lg border border-border/80 space-y-1 overflow-x-auto">
          {logs.map((logLine, index) => (
            <div key={index} className="leading-relaxed">
              {logLine}
            </div>
          ))}
        </Card>
      )}

      {/* Tab 4: History */}
      {activeTab === 'history' && (
        <Card className="overflow-hidden">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-xs font-medium text-muted-foreground">
              <tr>
                <th className="px-4 py-3">Version</th>
                <th className="px-4 py-3">Environment</th>
                <th className="px-4 py-3">Strategy</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Deployed By</th>
                <th className="px-4 py-3">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {history.map((h) => (
                <tr key={h.id} className="hover:bg-muted/30">
                  <td className="px-4 py-3 font-mono font-medium">{h.version}</td>
                  <td className="px-4 py-3 capitalize">{h.env}</td>
                  <td className="px-4 py-3 capitalize">{h.strategy.replace('-', ' ')}</td>
                  <td className="px-4 py-3">
                    <Badge tone={h.status === 'healthy' ? 'success' : 'warning'}>
                      {h.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">{h.author}</td>
                  <td className="px-4 py-3 text-muted-foreground">{h.time}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
