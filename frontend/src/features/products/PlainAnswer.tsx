import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Clock,
  Info,
  Loader2,
  LockKeyhole,
  MinusCircle,
  Play,
  RotateCw,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { describeError } from '@/api/errors';
import { useStartRun, useStartSandbox } from '@/api/queries';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import { cn } from '@/lib/utils';
import type { AssessmentAnswer, AssessmentCheck, GuidanceAction, Product, ReadinessRow } from '@/types/domain';
import { READINESS_ICON_TONE, resolveAction } from './answerActions';

const TONE_SURFACE = {
  info: 'border-info/25 bg-info/[0.06]',
  success: 'border-success/25 bg-success/[0.06]',
  warning: 'border-warning/30 bg-warning/[0.06]',
  danger: 'border-danger/30 bg-danger/[0.06]',
} as const;

const TONE_ICON_BOX = {
  info: 'bg-info/15 text-info',
  success: 'bg-success/15 text-success',
  warning: 'bg-warning/15 text-warning',
  danger: 'bg-danger/15 text-danger',
} as const;

const TONE_ICON = { info: Info, success: CheckCircle2, warning: AlertTriangle, danger: XCircle } as const;

/** The words for the verdict. Plain: no "inconclusive". */
const VERDICT: Record<'pass' | 'fail' | 'inconclusive', { label: string; tone: BadgeTone }> = {
  pass: { label: 'Passed', tone: 'success' },
  fail: { label: 'Problems found', tone: 'danger' },
  inconclusive: { label: 'Not finished: no pass yet', tone: 'warning' },
};

const ROW_ICON = { ok: CheckCircle2, pending: Clock, action: ShieldAlert, optional: CircleDashed, na: MinusCircle } as const;

function scrollTo(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

/**
 * One answer for the product: what happened, in plain words, with the one thing to do, and the same short
 * "is your app ready to test?" list for every kind of app. The verdict shown is the report's.
 */
export function PlainAnswer({ product, onOpenSettings }: { product: Product; onOpenSettings: () => void }) {
  const navigate = useNavigate();
  const start = useStartRun(product.id);
  const startApp = useStartSandbox(product.id);
  const a = product.assessment;
  if (!a?.answer) return null;
  const answer: AssessmentAnswer = a.answer;
  const rows = a.readiness ?? [];
  const checkOf = (key: string): AssessmentCheck | undefined => a.checks.find((c) => c.key === key);

  const isAppRunning = product.sandbox.status === 'running';
  const isAppBusy = product.sandbox.status === 'building' || product.sandbox.status === 'starting';

  // Vanish each process's "not tested" card once it is running/queued/finished,
  // and vanish stale "waiting for an earlier step" or "start-app" cards once the build is ready & running.
  const visibleNotTested = answer.notTested.filter((n) => {
    const check = checkOf(n.key);
    if (check && ['running', 'queued', 'passed', 'completed', 'done'].includes(check.status)) {
      return false;
    }
    if (isAppRunning && (n.guidance.action?.kind === 'start-app' || n.guidance.what.toLowerCase().includes('waiting for an earlier step'))) {
      return false;
    }
    return true;
  });

  // Once the app is built/running and no actionable untested items remain, vanish the incomplete-testing banner.
  if (isAppRunning && visibleNotTested.length === 0 && (a.status === 'preparing' || answer.tone === 'warning')) {
    return null;
  }

  const act = (action: GuidanceAction | null, check?: AssessmentCheck) => {
    if (!action) return;
    const step = resolveAction(action.kind, check);
    if (step.type === 'scroll') scrollTo(step.id);
    else if (step.type === 'settings') onOpenSettings();
    else if (step.type === 'open-run') navigate(`/runs/${step.runId}`);
    else if (step.type === 'rerun') start.mutate({ capability: step.capability, options: {}, approved: false });
    else if (step.type === 'start-app') {
      // Automatically detect if the app is already running or building instead of rebuilding it.
      if (isAppRunning) {
        if (check) start.mutate({ capability: check.key, options: {}, approved: false });
        return;
      }
      if (isAppBusy) return;
      startApp.mutate(undefined);
    }
  };

  // Checks with nothing for the user to do share one line instead of a card each.
  const waiting = visibleNotTested.filter((n) => n.guidance.code === 'please-wait');
  const actionable = visibleNotTested.filter((n) => n.guidance.code !== 'please-wait');

  const Icon = TONE_ICON[answer.tone];
  const verdict = answer.verdict ? VERDICT[answer.verdict] : null;

  return (
    <section aria-label="What happened" className="antigravity-card space-y-5 p-5">
      <div className={cn('flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4', TONE_SURFACE[answer.tone])}>
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <div className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-lg', TONE_ICON_BOX[answer.tone])}>
            <Icon className="h-4 w-4" aria-hidden />
          </div>
          <div className="min-w-0 flex-1 space-y-0.5">
            <p className="font-display text-sm font-semibold leading-snug text-foreground">{answer.headline}</p>
            {answer.tested.length > 0 && (
              <p className="text-xs text-muted-foreground">Tested: {answer.tested.map((t) => t.label).join(', ')}</p>
            )}
          </div>
        </div>
        {verdict && <Badge tone={verdict.tone}>{verdict.label}</Badge>}
      </div>

      {visibleNotTested.length > 0 && (
        <div className="space-y-2.5">
          <h3 className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">Not tested</h3>
          {waiting.length > 0 && (
            <p className="text-xs text-muted-foreground">Waiting, starts by itself: {waiting.map((n) => n.label).join(', ')}</p>
          )}
          <ul className="space-y-2.5">
            {actionable.map((n) => {
              const check = checkOf(n.key);
              const g = n.guidance;
              const asking = g.code.startsWith('needs-');
              const isStartAppAction = g.action?.kind === 'start-app';

              return (
                <li
                  key={n.key}
                  className="space-y-2 rounded-xl border border-border bg-background/60 p-4 transition-colors hover:border-primary/35"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      {asking && <LockKeyhole className="h-3.5 w-3.5 text-warning" aria-hidden />}
                      <span className="font-display text-xs font-semibold text-foreground">{n.label}</span>
                    </div>
                    {isStartAppAction && isAppRunning && (
                      <Badge tone="success">App is running</Badge>
                    )}
                    {isStartAppAction && isAppBusy && (
                      <Badge tone="info">
                        <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                        {product.sandbox.status === 'building' ? 'Building' : 'Starting'}
                      </Badge>
                    )}
                  </div>

                  <p className="text-sm font-medium text-foreground">
                    {isStartAppAction && isAppRunning
                      ? 'The app is now running and ready for this check.'
                      : g.what}
                  </p>

                  {!asking && g.why && !(isStartAppAction && isAppRunning) && (
                    <p className="text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">Why: </span>
                      {g.why}
                    </p>
                  )}
                  {!asking && g.fix && !(isStartAppAction && isAppRunning) && (
                    <p className="text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">What to do: </span>
                      {g.fix}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {g.action && (
                      <EditOnly>
                        {isStartAppAction && isAppRunning ? (
                          <Button
                            size="sm"
                            onClick={() => act(g.action, check)}
                            disabled={start.isPending}
                          >
                            <RotateCw className="h-3.5 w-3.5" />
                            Run this check
                          </Button>
                        ) : isStartAppAction && isAppBusy ? (
                          <Button size="sm" variant="outline" disabled>
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            {product.sandbox.status === 'building' ? 'Building app…' : 'Starting app…'}
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            onClick={() => act(g.action, check)}
                            disabled={start.isPending || startApp.isPending}
                          >
                            {isStartAppAction && <Play className="h-3.5 w-3.5" />}
                            {g.action.label}
                          </Button>
                        )}
                      </EditOnly>
                    )}
                    {check?.runId && g.action?.kind !== 'run' && (
                      <Button size="sm" variant="ghost" onClick={() => navigate(`/runs/${check.runId}`)}>
                        See details
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {startApp.isPending && !isAppRunning && (
        <Notice tone="info" title="Checking and starting the app. This page updates automatically." />
      )}
      {(start.isError || startApp.isError) && !isAppBusy && (
        <Notice tone="danger" title={describeError(start.error ?? startApp.error).message} />
      )}

      {rows.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
            Is your app ready to test?
          </h3>
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-background/40">
            {rows.map((r: ReadinessRow) => {
              const RowIcon = ROW_ICON[r.state];
              const rowIsStartApp = r.action?.kind === 'start-app';
              return (
                <li key={r.key} className="flex flex-wrap items-center gap-3 px-3.5 py-2.5">
                  <RowIcon className={cn('h-4 w-4 shrink-0', READINESS_ICON_TONE[r.state])} aria-label={r.state} />
                  <span className="w-44 shrink-0 text-xs font-medium text-foreground">{r.label}</span>
                  <span className="min-w-0 flex-1 text-xs text-muted-foreground">{r.text}</span>
                  {r.action && !(rowIsStartApp && isAppRunning) && (
                    <EditOnly>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={rowIsStartApp && isAppBusy}
                        onClick={() => act(r.action, checkOf(r.key))}
                      >
                        {rowIsStartApp && isAppBusy ? 'Starting…' : r.action.label}
                      </Button>
                    </EditOnly>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
