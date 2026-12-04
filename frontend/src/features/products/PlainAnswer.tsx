import { useNavigate } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, CircleDashed, Clock, Info, LockKeyhole, MinusCircle, ShieldAlert, XCircle } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useStartRun, useStartSandbox } from '@/api/queries';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import { cn } from '@/lib/utils';
import type { AssessmentAnswer, AssessmentCheck, GuidanceAction, Product, ReadinessRow } from '@/types/domain';
import { READINESS_ICON_TONE, resolveAction } from './answerActions';

const TONE_BORDER = { info: 'border-info/40', success: 'border-success/40', warning: 'border-warning/50', danger: 'border-danger/50' } as const;
const TONE_ICON = { info: Info, success: CheckCircle2, warning: AlertTriangle, danger: XCircle } as const;
const TONE_COLOR = { info: 'text-info', success: 'text-success', warning: 'text-warning', danger: 'text-danger' } as const;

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

  const act = (action: GuidanceAction | null, check?: AssessmentCheck) => {
    if (!action) return;
    const step = resolveAction(action.kind, check);
    if (step.type === 'scroll') scrollTo(step.id);
    else if (step.type === 'settings') onOpenSettings();
    else if (step.type === 'open-run') navigate(`/runs/${step.runId}`);
    else if (step.type === 'rerun') start.mutate({ capability: step.capability, options: {}, approved: false });
    else if (step.type === 'start-app') startApp.mutate(undefined);
  };

  const Icon = TONE_ICON[answer.tone];
  const verdict = answer.verdict ? VERDICT[answer.verdict] : null;

  return (
    <section aria-label="What happened" className="space-y-4 rounded-xl border bg-card p-4">
      <div className={cn('flex flex-wrap items-start gap-3 rounded-lg border-l-4 bg-muted/20 p-3', TONE_BORDER[answer.tone])}>
        <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', TONE_COLOR[answer.tone])} aria-hidden />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-sm font-semibold leading-snug">{answer.headline}</p>
          {answer.tested.length > 0 && (
            <p className="text-xs text-muted-foreground">Tested: {answer.tested.map((t) => t.label).join(', ')}</p>
          )}
        </div>
        {verdict && <Badge tone={verdict.tone}>{verdict.label}</Badge>}
      </div>

      {answer.notTested.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Not tested</h3>
          <ul className="space-y-2">
            {answer.notTested.map((n) => {
              const check = checkOf(n.key);
              const g = n.guidance;
              const asking = g.code.startsWith('needs-'); // the "waiting for you" box above already says all of it
              return (
                <li key={n.key} className={cn('space-y-1.5 rounded-lg border-l-4 border bg-card p-3', TONE_BORDER[g.tone])}>
                  <div className="flex flex-wrap items-center gap-2">
                    {asking && <LockKeyhole className="h-3.5 w-3.5 text-warning" aria-hidden />}
                    <span className="text-xs font-semibold">{n.label}</span>
                  </div>
                  <p className="text-sm font-medium">{g.what}</p>
                  {!asking && g.why && (
                    <p className="text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">Why: </span>
                      {g.why}
                    </p>
                  )}
                  {!asking && g.fix && (
                    <p className="text-xs">
                      <span className="font-medium">What to do: </span>
                      {g.fix}
                    </p>
                  )}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {g.action && (
                      <EditOnly>
                        <Button size="sm" onClick={() => act(g.action, check)} disabled={start.isPending || startApp.isPending}>
                          {g.action.label}
                        </Button>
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
      {startApp.isPending && <Notice tone="info" title="Starting the app. This can take a minute. This page updates by itself." />}
      {(start.isError || startApp.isError) && <Notice tone="danger" title={describeError(start.error ?? startApp.error).message} />}

      {rows.length > 0 && (
        <div className="space-y-1.5">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Is your app ready to test?</h3>
          <ul className="divide-y rounded-lg border">
            {rows.map((r: ReadinessRow) => {
              const RowIcon = ROW_ICON[r.state];
              return (
                <li key={r.key} className="flex flex-wrap items-center gap-3 px-3 py-2">
                  <RowIcon className={cn('h-4 w-4 shrink-0', READINESS_ICON_TONE[r.state])} aria-label={r.state} />
                  <span className="w-44 shrink-0 text-xs font-medium">{r.label}</span>
                  <span className="min-w-0 flex-1 text-xs text-muted-foreground">{r.text}</span>
                  {r.action && (
                    <EditOnly>
                      <Button size="sm" variant="outline" onClick={() => act(r.action, checkOf(r.key))}>
                        {r.action.label}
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
