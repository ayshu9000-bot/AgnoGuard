import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, Loader2, Play, Sparkles, Square } from 'lucide-react';
import { usePlanActions, useProductPlans } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Textarea } from '@/components/ui/form';
import type { PlanItemStatus, Product, TestPlan, TestPlanItem } from '@/types/domain';
import { CAPABILITY_LABELS } from './RunBadges';

const ITEM: Record<PlanItemStatus, { label: string; tone: BadgeTone }> = {
  planned: { label: 'Planned', tone: 'neutral' },
  running: { label: 'Running', tone: 'info' },
  done: { label: 'Done', tone: 'success' },
  failed: { label: 'Error', tone: 'danger' },
  blocked: { label: 'Blocked', tone: 'warning' },
  skipped: { label: 'Skipped', tone: 'neutral' },
  cancelled: { label: 'Stopped', tone: 'neutral' },
};

export function PlanCard({ product }: { product: Product }) {
  const plans = useProductPlans(product.id);
  const actions = usePlanActions(product.id);
  const [text, setText] = useState('');
  const [approved, setApproved] = useState(false);
  const plan = plans.data?.[0];
  const busy = plan?.status === 'drafting' || plan?.status === 'running';
  const ready = product.status === 'ready';
  const error = actions.create.error ?? actions.run.error ?? actions.cancel.error;

  return (
    <Card>
      <CardHeader title="Plan with AI" />
      <div className="space-y-4 p-4">
        <EditOnly>
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              setApproved(false);
              actions.create.mutate(text.trim(), { onSuccess: () => setText('') });
            }}
          >
            <label htmlFor="plan-request" className="sr-only">
              What to test
            </label>
            <Textarea
              id="plan-request"
              rows={3}
              maxLength={1000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Check that people can sign up, log in and place an order, and that it copes with 50 users."
            />
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-muted-foreground">Say what and how, in your own words.</span>
              <Button type="submit" size="sm" disabled={!ready || busy || text.trim().length < 5 || actions.create.isPending}>
                {actions.create.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />}
                Make plan
              </Button>
            </div>
          </form>
        </EditOnly>

        {error && <Notice tone="danger" title={describeError(error).message} />}

        {plan && (
          <PlanView
            plan={plan}
            approved={approved}
            onApproved={setApproved}
            onRun={() => actions.run.mutate({ id: plan.id, approved })}
            onStop={() => actions.cancel.mutate(plan.id)}
            pending={actions.run.isPending || actions.cancel.isPending}
          />
        )}
      </div>
    </Card>
  );
}

function PlanView({ plan, approved, onApproved, onRun, onStop, pending }: { plan: TestPlan; approved: boolean; onApproved: (v: boolean) => void; onRun: () => void; onStop: () => void; pending: boolean }) {
  if (plan.status === 'drafting') {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Planning…
      </p>
    );
  }
  const needing = plan.items.filter((i) => i.needsApproval).map((i) => CAPABILITY_LABELS[i.capability]);
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">“{plan.request}”</p>
      {plan.status === 'failed' && <Notice tone="warning" title={plan.error ?? 'No plan'} />}
      {plan.summary && plan.status !== 'failed' && <p className="text-sm">{plan.summary}</p>}

      {plan.items.length > 0 && (
        <ul className="divide-y rounded-md border">
          {plan.items.map((item) => (
            <PlanItemRow key={item.id} item={item} />
          ))}
        </ul>
      )}

      {plan.notPlanned.length > 0 && (
        <div className="rounded-md border border-dashed p-3 text-xs">
          <div className="mb-1 font-medium">Not planned</div>
          <ul className="space-y-1 text-muted-foreground">
            {plan.notPlanned.map((n) => (
              <li key={n.what}>
                <span className="text-foreground">{n.what}.</span> {n.why}
              </li>
            ))}
          </ul>
        </div>
      )}

      {plan.status === 'ready' && (
        <EditOnly>
          <div className="space-y-2">
            {plan.needsApproval && (
              <div className="rounded-md border border-warning/40 bg-warning/5 p-3">
                <CheckOption checked={approved} onChange={onApproved} label={`I approve ${needing.join(' and ')}`} description="Sends data-changing requests or higher load to the app." />
              </div>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" size="sm" onClick={onStop} disabled={pending}>
                Discard
              </Button>
              <Button size="sm" onClick={onRun} disabled={pending || (plan.needsApproval && !approved)}>
                {pending ? <Loader2 className="animate-spin" /> : <Play />}
                Run plan
              </Button>
            </div>
          </div>
        </EditOnly>
      )}
      {plan.status === 'running' && (
        <EditOnly>
          <div className="flex justify-end">
            <Button variant="outline" size="sm" onClick={onStop} disabled={pending}>
              <Square /> Stop
            </Button>
          </div>
        </EditOnly>
      )}
    </div>
  );
}

function PlanItemRow({ item }: { item: TestPlanItem }) {
  const meta = ITEM[item.status];
  const goals = Array.isArray(item.options.goals) ? (item.options.goals as string[]) : [];
  return (
    <li className="flex items-start justify-between gap-3 px-3 py-2.5">
      <div className="min-w-0 space-y-0.5">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{CAPABILITY_LABELS[item.capability]}</span>
          <span className="text-muted-foreground">{item.title}</span>
          {item.needsApproval && <Badge tone="warning">Needs approval</Badge>}
        </div>
        {item.why && <p className="text-xs text-muted-foreground">{item.why}</p>}
        {goals.length > 0 && (
          <ul className="list-disc pl-4 text-xs text-muted-foreground">
            {goals.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        )}
        {item.detail && <p className="text-xs text-warning">{item.detail}</p>}
      </div>
      <div className="flex shrink-0 items-center gap-2 text-xs">
        <Badge tone={meta.tone}>
          {item.status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
          {meta.label}
        </Badge>
        {item.status === 'done' && item.failed ? <span className="text-danger">{item.failed} failed</span> : null}
        {item.runId && (
          <Link to={`/runs/${item.runId}`} className="inline-flex items-center text-primary hover:underline">
            View <ChevronRight className="h-3.5 w-3.5" />
          </Link>
        )}
      </div>
    </li>
  );
}
