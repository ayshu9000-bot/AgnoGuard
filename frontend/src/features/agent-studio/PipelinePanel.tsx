import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowUp, ListOrdered, Loader2, Radio, RotateCcw, Save } from 'lucide-react';
import { useProducts, useResetWorkflow, useSaveWorkflow } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState, Notice, Skeleton } from '@/components/ui/feedback';
import { CheckOption, Select } from '@/components/ui/form';
import type { Product } from '@/types/domain';
import { clean, signature, toDraft, toInput, type Draft } from './pipeline';

/** The real workflow of a product's latest assessment: order, on/off, conditions. */
export function PipelinePanel() {
  const products = useProducts();
  const items = (products.data?.data ?? []).filter((p) => p.assessment && p.status === 'ready');
  const [id, setId] = useState('');
  const product = items.find((p) => p.id === id) ?? items[0];

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[760px] space-y-4 p-6">
        {products.isPending ? (
          <Skeleton className="h-40 w-full" />
        ) : !product ? (
          <EmptyState icon={ListOrdered} title="No product yet" description="Add a product first." />
        ) : (
          <>
            <Select aria-label="Product" value={product.id} onChange={(e) => setId(e.target.value)} className="max-w-sm">
              {items.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
            <Link to={`/agent-studio?mode=live&assessment=${encodeURIComponent(product.assessment!.id)}`} className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
              <Radio className="h-3.5 w-3.5" aria-hidden /> Live
            </Link>
            {/* Keyed by the assessment and its steps: a fresh draft after every save or run. */}
            <Editor key={`${product.assessment!.id}:${JSON.stringify(product.assessment!.workflow)}`} product={product} />
          </>
        )}
      </div>
    </div>
  );
}

function Editor({ product }: { product: Product }) {
  const a = product.assessment!;
  const [steps, setSteps] = useState<Draft[]>(() => toDraft(a.workflow));
  const save = useSaveWorkflow();
  const reset = useResetWorkflow();
  const readOnly = a.stopped;
  const dirty = signature(steps) !== signature(toDraft(a.workflow));

  const update = (next: Draft[]) => setSteps(clean(next));
  const move = (i: number, d: -1 | 1) => {
    const next = [...steps];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    update(next);
  };
  const patch = (i: number, p: Partial<Draft>) => update(steps.map((s, j) => (j === i ? { ...s, ...p } : s)));
  const error = save.isError ? save.error : reset.isError ? reset.error : null;

  return (
    <div className="space-y-4">
      {readOnly && <Notice tone="info" title="Finished. It can't be changed." />}
      <ol className="divide-y rounded-lg border bg-card">
        {steps.map((s, i) => (
          <li key={s.capability} className="flex flex-wrap items-center gap-3 px-4 py-3">
            <span className="w-5 text-sm tabular-nums text-muted-foreground">{i + 1}</span>
            <div className="min-w-[8rem] flex-1">
              <div className="flex items-center gap-2 text-sm font-medium">
                {s.label}
                {s.manual && <Badge tone="warning">Needs approval</Badge>}
              </div>
              <div className="text-xs text-muted-foreground">{s.reason ?? s.state}</div>
            </div>
            <EditOnly>
              <Select
                aria-label={`Run ${s.label} if`}
                value={s.runIf ? `${s.runIf.after}:${s.runIf.result}` : ''}
                disabled={readOnly || s.locked || !s.enabled}
                onChange={(e) => {
                  const [after, result] = e.target.value.split(':');
                  patch(i, { runIf: e.target.value ? ({ after, result } as Draft['runIf']) : null });
                }}
                className="h-8 w-48 text-xs"
              >
                <option value="">Always</option>
                {steps
                  .slice(0, i)
                  .filter((x) => x.enabled)
                  .flatMap((x) => [
                    <option key={`${x.capability}:passed`} value={`${x.capability}:passed`}>
                      If {x.label} passed
                    </option>,
                    <option key={`${x.capability}:not-passed`} value={`${x.capability}:not-passed`}>
                      If {x.label} did not pass
                    </option>,
                  ])}
              </Select>
              <div className="w-20">
                <CheckOption checked={s.enabled} disabled={readOnly || s.locked} onChange={(v) => patch(i, { enabled: v })} label="On" />
              </div>
              <div className="flex">
                <Button variant="ghost" size="icon" aria-label={`Move ${s.label} up`} disabled={readOnly || i === 0} onClick={() => move(i, -1)}>
                  <ArrowUp />
                </Button>
                <Button variant="ghost" size="icon" aria-label={`Move ${s.label} down`} disabled={readOnly || i === steps.length - 1} onClick={() => move(i, 1)}>
                  <ArrowDown />
                </Button>
              </div>
            </EditOnly>
          </li>
        ))}
      </ol>
      {error && <Notice tone="danger" title={describeError(error).message} />}
      <EditOnly>
        <div className="flex gap-2">
          <Button
            disabled={readOnly || !dirty || save.isPending}
            onClick={() => save.mutate({ assessmentId: a.id, steps: toInput(steps) })}
          >
            {save.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save
          </Button>
          <Button variant="outline" disabled={readOnly || reset.isPending} onClick={() => reset.mutate(a.id)}>
            <RotateCcw /> Default
          </Button>
        </div>
      </EditOnly>
    </div>
  );
}

