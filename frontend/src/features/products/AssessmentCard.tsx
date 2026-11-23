import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { Check, ChevronRight, Circle, ClipboardCheck, Loader2, Lock, Mail, Minus, Play, Plus, Square, X, type LucideIcon } from 'lucide-react';
import { useFinishAssessment, useNewAssessment } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { EmptyState, Notice } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/form';
import type { AssessmentCheck, AssessmentStep, CheckKey, CheckStatus, Product, RunnableCheck, StepStatus } from '@/types/domain';
import { cn } from '@/lib/utils';
import { AssessmentKindPicker, EMAIL_PATTERN, KIND_CHECKS, kindFromChecks, type AssessmentKind } from './ChecksPicker';
import { ReportPanel } from './ReportPanel';

const CHECK_META: Record<CheckStatus, { label: string; tone: BadgeTone }> = {
  waiting: { label: 'Waiting', tone: 'neutral' },
  ready: { label: 'Ready', tone: 'primary' },
  running: { label: 'Running', tone: 'info' },
  done: { label: 'Done', tone: 'success' },
  failed: { label: 'Error', tone: 'danger' },
  blocked: { label: 'Blocked', tone: 'warning' },
  skipped: { label: 'Skipped', tone: 'neutral' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
};

const STEP_META: Record<StepStatus, { icon: LucideIcon; className: string }> = {
  done: { icon: Check, className: 'border-success bg-success text-white' },
  active: { icon: Loader2, className: 'border-info text-info [&>svg]:animate-spin' },
  failed: { icon: X, className: 'border-danger bg-danger text-white' },
  blocked: { icon: Lock, className: 'border-warning text-warning' },
  skipped: { icon: Minus, className: 'border-border text-muted-foreground' },
  pending: { icon: Circle, className: 'border-border text-muted-foreground/40' },
};

const GROUP_LABELS = { testing: 'Testing', security: 'Security', deployment: 'Deployment' } as const;

/** Checks that can be started from here today. */
const RUNNABLE: Record<RunnableCheck, ReadonlyArray<string>> = { ui: ['ready'], api: ['ready', 'needs-spec'], performance: ['ready'], security: ['ready'], deployment: ['ready'] };
const isRunnable = (key: CheckKey): key is RunnableCheck => key in RUNNABLE;

export function AssessmentCard({ product, onRun }: { product: Product; onRun: (check: RunnableCheck) => void }) {
  const [creating, setCreating] = useState(false);
  const finish = useFinishAssessment();
  const a = product.assessment;
  const canFinish = a && product.status === 'ready' && !a.stopped && (a.status === 'running' || a.status === 'needs-action');
  const onFinish = () => {
    if (!a) return;
    if (a.status === 'running' && !window.confirm('Stop the running check and build the report now?')) return;
    finish.mutate(a.id);
  };
  const canStart = (key: RunnableCheck) =>
    product.capabilities.some((c) => c.key === key && RUNNABLE[key].includes(c.status)) && (key === 'security' || product.target?.environment !== 'production');

  return (
    <Card>
      <CardHeader
        title="Assessment"
        actions={
          <div className="flex items-center gap-3">
            {a && (
              <span className="hidden items-center gap-1 text-xs text-muted-foreground sm:inline-flex" title="Report goes to">
                <Mail className="h-3.5 w-3.5" aria-hidden /> {a.ownerEmail}
              </span>
            )}
            <EditOnly>
              {canFinish && (
                <Button variant="outline" size="sm" disabled={finish.isPending} onClick={onFinish} title="Stop and build the report">
                  {finish.isPending ? <Loader2 className="animate-spin" /> : <Square />} Finish now
                </Button>
              )}
              <Button variant="outline" size="sm" onClick={() => setCreating(true)}>
                <Plus /> New
              </Button>
            </EditOnly>
          </div>
        }
      />
      {a ? (
        <>
          <Notice tone={a.next.tone} title={a.next.message} className="mx-4 mt-4" />
          {finish.isError && <Notice tone="danger" title={describeError(finish.error).message} className="mx-4 mt-2" />}
          <StepTrack steps={a.steps} />
          <ReportPanel assessment={a} />
          <ul className="divide-y border-t">
            {a.checks.map((c, i) => (
              <CheckRow
                key={c.key}
                check={c}
                groupStart={c.group !== a.checks[i - 1]?.group ? GROUP_LABELS[c.group] : null}
                canRun={isRunnable(c.key) && canStart(c.key) && c.status !== 'running' && c.status !== 'waiting'}
                onRun={() => isRunnable(c.key) && onRun(c.key)}
              />
            ))}
          </ul>
        </>
      ) : (
        <EmptyState icon={ClipboardCheck} title="No assessment" description="Choose checks to run." className="py-8" />
      )}
      <NewAssessmentDialog product={product} open={creating} onOpenChange={setCreating} />
    </Card>
  );
}

function StepTrack({ steps }: { steps: AssessmentStep[] }) {
  return (
    <ol className="grid grid-cols-3 gap-y-4 px-4 py-4 sm:grid-cols-6" aria-label="Progress">
      {steps.map((s, i) => {
        const meta = STEP_META[s.status];
        const Icon = meta.icon;
        return (
          <li key={s.key} className="relative flex flex-col items-center text-center">
            {i > 0 && <span className="absolute right-1/2 top-3 hidden h-px w-full bg-border sm:block" aria-hidden />}
            <span className={cn('relative z-10 flex h-6 w-6 items-center justify-center rounded-full border bg-card', meta.className)}>
              <Icon className="h-3.5 w-3.5" aria-hidden />
            </span>
            <span className="mt-1.5 text-xs font-medium">{s.label}</span>
            <span className="text-[11px] leading-tight text-muted-foreground">{s.detail ?? ' '}</span>
            <span className="sr-only">{s.status}</span>
          </li>
        );
      })}
    </ol>
  );
}

function CheckRow({
  check: c,
  groupStart,
  canRun,
  onRun,
}: {
  check: AssessmentCheck;
  groupStart: string | null;
  canRun: boolean;
  onRun: () => void;
}) {
  const meta = CHECK_META[c.status];
  return (
    <li className="flex items-center justify-between gap-3 px-4 py-3">
      <div className="min-w-0">
        {groupStart && groupStart !== c.label && (
          <div className="text-[11px] uppercase tracking-wider text-muted-foreground">{groupStart}</div>
        )}
        <span className="text-sm font-medium">{c.label}</span>
      </div>
      <span className="flex items-center gap-2 text-xs text-muted-foreground">
        <span className="hidden truncate sm:inline">{c.reason}</span>
        <Badge tone={meta.tone}>
          {c.status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
          {meta.label}
        </Badge>
        {c.runId && (
          <Link to={`/runs/${c.runId}`} className="inline-flex items-center text-primary hover:underline">
            View <ChevronRight className="h-3.5 w-3.5" />
          </Link>
        )}
        {canRun && (
          <EditOnly>
            <Button size="sm" onClick={onRun}>
              <Play /> {c.runId ? 'Run again' : 'Run'}
            </Button>
          </EditOnly>
        )}
      </span>
    </li>
  );
}

function NewAssessmentDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [kind, setKind] = useState<AssessmentKind>(product.assessment ? kindFromChecks(product.assessment.checks.map((c) => c.key)) : 'full');
  const [ownerEmail, setOwnerEmail] = useState(product.assessment?.ownerEmail ?? '');
  const [touched, setTouched] = useState(false);
  const create = useNewAssessment(product.id);
  const emailError = EMAIL_PATTERN.test(ownerEmail.trim()) ? null : 'Enter a valid email';

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (emailError) return;
    create.mutate({ checks: KIND_CHECKS[kind], ownerEmail: ownerEmail.trim() }, { onSuccess: () => onOpenChange(false) });
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) create.reset();
        onOpenChange(o);
      }}
    >
      <DialogContent title="New assessment" description={product.name}>
        <form onSubmit={submit} className="space-y-4" noValidate>
          <AssessmentKindPicker value={kind} onChange={setKind} />
          <Field label="Owner email" error={touched ? emailError : null}>
            {(id) => <Input id={id} type="email" value={ownerEmail} onChange={(e) => setOwnerEmail(e.target.value)} placeholder="name@company.com" />}
          </Field>
          {create.isError && <Notice tone="danger" title={describeError(create.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending && <Loader2 className="animate-spin" />}
              Start
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
