import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, ChevronRight, Download, ShieldCheck, Square } from 'lucide-react';
import { useCancelRun, useTestRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { testRunService } from '@/api/services';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { SeverityBadge } from '@/components/ui/status';
import type { TestResult, TestRunDetail } from '@/types/domain';
import { useNow } from '@/lib/hooks';
import { cn, durationBetween, formatDateTime } from '@/lib/utils';
import { CAPABILITY_LABELS, ResultStatusBadge, RunStatusPill } from './RunBadges';

export function TestRunPage() {
  const { runId = '' } = useParams();
  const query = useTestRun(runId);
  if (query.isPending) return <div className="mx-auto max-w-[1100px] space-y-4 p-6"><Skeleton className="h-8 w-64" /><Skeleton className="h-64 w-full" /></div>;
  if (query.isError) return <div className="mx-auto max-w-[1100px] p-6"><ErrorState error={query.error} onRetry={() => void query.refetch()} /></div>;
  return <RunView run={query.data} />;
}

function RunView({ run }: { run: TestRunDetail }) {
  const active = run.status === 'queued' || run.status === 'running';
  const now = useNow(1000, active);
  const cancel = useCancelRun(run);
  const s = (run.summary ?? {}) as Record<string, unknown>;
  const [filter, setFilter] = useState<'issues' | 'all'>('issues');
  const issues = run.results.filter((r) => r.status !== 'passed');
  const shown = filter === 'issues' ? issues : run.results;

  const duration = { label: 'Duration', value: durationBetween(run.startedAt, run.finishedAt, now) };
  const tools = ((s.tools ?? []) as Array<{ name: string; status: string }>);
  const stats: Array<{ label: string; value: unknown; tone?: string }> =
    run.capability === 'deployment'
      ? [
          { label: 'Gaps', value: s.failed, tone: 'text-warning' },
          { label: 'Medium', value: s.medium, tone: 'text-warning' },
          { label: 'Low', value: s.low },
          { label: 'Ready', value: s.passed, tone: 'text-success' },
          { label: 'Not checked', value: s.skipped },
          duration,
        ]
      : run.capability === 'security'
      ? [
          { label: 'Critical', value: s.critical, tone: 'text-danger' },
          { label: 'High', value: s.high, tone: 'text-danger' },
          { label: 'Medium', value: s.medium, tone: 'text-warning' },
          { label: 'Low', value: s.low },
          { label: 'Scanners', value: tools.length ? `${tools.filter((t) => t.status === 'ok').length}/${tools.length} ran` : undefined },
          duration,
        ]
      : run.capability === 'performance'
      ? [
          { label: 'Requests', value: s.requests },
          { label: 'Req/s', value: s.rps },
          { label: 'p95', value: s.p95Ms !== undefined ? `${s.p95Ms} ms` : undefined },
          { label: 'Errors', value: s.errorRate !== undefined ? `${s.errorRate}%` : undefined, tone: Number(s.errorRate) > 0 ? 'text-danger' : undefined },
          { label: 'Users', value: s.users },
          duration,
        ]
      : run.capability === 'ui'
      ? [
          { label: 'Pages', value: s.pages },
          { label: 'Broken', value: s.brokenPages, tone: 'text-danger' },
          { label: 'JS errors', value: s.jsErrors, tone: 'text-danger' },
          { label: 'Failed requests', value: s.failedRequests, tone: 'text-warning' },
          { label: 'Journeys', value: s.journeys ? `${s.journeysPassed}/${s.journeys} passed` : undefined },
          duration,
        ]
      : [
          { label: 'Failed', value: s.failed, tone: 'text-danger' },
          { label: 'Passed', value: s.passed, tone: 'text-success' },
          { label: 'Errors', value: s.errors, tone: 'text-warning' },
          { label: 'Endpoints', value: s.operationsTested !== undefined ? `${s.operationsTested}/${s.operationsTotal}` : undefined },
          { label: 'Requests', value: s.testCasesGenerated },
          duration,
        ];
  const endpointStats = run.capability === 'performance' ? ((run.metrics?.endpoints ?? []) as EndpointStat[]) : [];

  return (
    <div className="mx-auto max-w-[1100px] space-y-6 p-6">
      <div>
        <Link to={`/products/${run.productId}`} className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" /> Product
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight">{CAPABILITY_LABELS[run.capability]} {run.capability === 'security' ? 'scan' : run.capability === 'deployment' ? 'check' : 'test'}</h1>
              <RunStatusPill status={run.status} />
            </div>
            <p className="mt-1 font-mono text-xs text-muted-foreground">
              {run.targetUrl} · {run.tool ?? '—'} {run.toolVersion ?? ''} · {formatDateTime(run.createdAt)}
            </p>
          </div>
          {active && (
            <EditOnly>
              <Button variant="outline" size="sm" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                <Square /> Stop
              </Button>
            </EditOnly>
          )}
        </div>
      </div>

      {run.status === 'blocked' && (
        <Notice tone="warning" title={run.statusDetail ?? 'Blocked'}>
          {BLOCKED_HELP[run.statusDetail ?? ''] ?? 'The test could not start, so nothing was tested. This is not a pass.'}
        </Notice>
      )}
      {run.status === 'error' && <Notice tone="danger" title={run.statusDetail ?? 'Tool error'}>{run.error}</Notice>}
      {cancel.isError && <Notice tone="danger" title={describeError(cancel.error).message} />}
      {run.approvedBy && run.status !== 'blocked' && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <ShieldCheck className="h-3.5 w-3.5" /> {APPROVED_LABEL[run.capability] ?? 'Approved'} by {run.approvedBy}
        </p>
      )}

      <Card className="grid grid-cols-3 divide-x sm:grid-cols-6">
        {stats.map((st) => (
          <div key={st.label} className="p-4">
            <div className="text-xs text-muted-foreground">{st.label}</div>
            <div className={cn('mt-1 text-xl font-semibold tabular-nums', ((typeof st.value === 'number' && st.value > 0) || typeof st.value === 'string') && st.tone)}>
              {st.value === undefined || st.value === null ? '—' : String(st.value)}
            </div>
          </div>
        ))}
      </Card>

      {endpointStats.length > 0 && (
        <Card>
          <CardHeader title="Endpoints" />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  {['Endpoint', 'Requests', 'Req/s', 'p50', 'p95', 'p99', 'Errors'].map((h, i) => (
                    <th key={h} scope="col" className={cn('px-4 py-2 font-medium', i > 0 && 'text-right')}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {endpointStats.map((e) => (
                  <tr key={e.name} className="border-b last:border-0">
                    <td className="max-w-[280px] truncate px-4 py-2 font-mono text-xs">{e.name}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{e.requests}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{e.rps}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{e.p50Ms} ms</td>
                    <td className="px-4 py-2 text-right tabular-nums">{e.p95Ms} ms</td>
                    <td className="px-4 py-2 text-right tabular-nums">{e.p99Ms} ms</td>
                    <td className={cn('px-4 py-2 text-right tabular-nums', e.errorRate > 0 && 'text-danger')}>{e.errorRate}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <Card>
        <CardHeader
          title="Results"
          actions={
            <div className="flex rounded-md border p-0.5 text-xs">
              {(['issues', 'all'] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setFilter(f)}
                  className={cn('rounded px-2 py-1', filter === f ? 'bg-muted font-medium' : 'text-muted-foreground')}
                >
                  {f === 'issues' ? `Issues (${issues.length})` : `All (${run.results.length})`}
                </button>
              ))}
            </div>
          }
        />
        {active && run.results.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">{run.statusDetail ?? 'Running'}…</p>
        ) : shown.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">{filter === 'issues' ? 'No issues found.' : 'No results.'}</p>
        ) : (
          <ul className="divide-y">
            {shown.map((r) => (
              <ResultRow key={r.id} result={r} runId={run.id} security={run.capability === 'security' || run.capability === 'deployment'} />
            ))}
          </ul>
        )}
      </Card>

      {run.artifacts.length > 0 && (
        <Card>
          <CardHeader title="Evidence" />
          <ul className="divide-y">
            {run.artifacts.map((a) => (
              <li key={a.name} className="flex items-center gap-3 px-4 py-2 text-sm">
                <span className="min-w-0 flex-1 truncate">{a.label}</span>
                <span className="hidden font-mono text-[11px] text-muted-foreground sm:inline" title={`SHA-256 ${a.sha256}`}>
                  {a.sha256.slice(0, 12)}
                </span>
                <span className="text-xs text-muted-foreground">{formatBytes(a.bytes)}</span>
                <a href={testRunService.artifactUrl(run.id, a.name)} download className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label={`Download ${a.label}`}>
                  <Download className="h-4 w-4" />
                </a>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function ResultRow({ result: r, runId, security }: { result: TestResult; runId: string; security: boolean }) {
  const [open, setOpen] = useState(false);
  const hasDetail = Boolean(r.description || r.expected || r.actual || r.reproduction || r.error || r.screenshot);
  return (
    <li>
      <button
        type="button"
        onClick={() => hasDetail && setOpen((o) => !o)}
        className={cn('flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm', hasDetail && 'hover:bg-muted/40')}
        aria-expanded={hasDetail ? open : undefined}
      >
        <ChevronRight className={cn('h-4 w-4 shrink-0 text-muted-foreground transition-transform', open && 'rotate-90', !hasDetail && 'invisible')} />
        <ResultStatusBadge status={r.status} />
        {r.severity && <SeverityBadge severity={r.severity} />}
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{r.name}</span>
        {r.code && <span className="hidden font-mono text-[11px] text-muted-foreground md:inline">{r.code}</span>}
      </button>
      {open && (
        <div className="space-y-3 border-t bg-muted/20 px-11 py-3 text-xs">
          {/* All tool output is rendered as plain text, never as HTML. */}
          {r.description && <Detail label="What happened" value={r.description} />}
          {r.actual && <Detail label={security ? 'Found' : 'Actual'} value={r.actual} />}
          {r.expected && <Detail label={security ? 'What to do' : 'Expected'} value={r.expected} />}
          {r.error && <Detail label="Error" value={r.error} />}
          {r.reproduction && <Detail label="Reproduce" value={r.reproduction} mono />}
          {r.screenshot && (
            <img
              src={testRunService.artifactUrl(runId, r.screenshot)}
              alt={`Screenshot of ${r.name}`}
              loading="lazy"
              className="max-h-80 rounded border bg-card"
            />
          )}
        </div>
      )}
    </li>
  );
}

function Detail({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div>
      <div className="mb-0.5 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{label}</div>
      <pre className={cn('max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-card p-2', mono ? 'font-mono' : 'font-sans')}>{value}</pre>
    </div>
  );
}

const APPROVED_LABEL: Record<string, string> = {
  api: 'State-changing requests approved',
  performance: 'High load approved',
  ui: 'Form submits approved',
};

/** Plain explanations for blocked runs. Nothing was sent to the app in any of these cases. */
const BLOCKED_HELP: Record<string, string> = {
  'No API spec found':
    "API testing needs an OpenAPI (Swagger) file that lists the app's endpoints. This app doesn't have one, so nothing was tested. Normal for PHP and Flask sites. Performance testing still works. To enable API testing, add an openapi.json or openapi.yaml to the repo.",
  'Target unreachable': "The app didn't answer. Check the Sandbox card (it may have stopped) or the Live URL, then run again.",
  'Unknown spec file.': 'The chosen spec file is not in the repository.',
  "Spec URL must be on the target's host.": 'The spec URL must be on the same address as the app.',
};

interface EndpointStat {
  name: string;
  requests: number;
  rps: number;
  p50Ms: number;
  p95Ms: number;
  p99Ms: number;
  errorRate: number;
}

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
