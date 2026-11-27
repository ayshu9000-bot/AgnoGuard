import { memo, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { Check, Flag, Loader2, Play, Radio, RotateCcw, Save, Scale, X } from 'lucide-react';
import { useCanEdit, useProducts, useResetWorkflow, useSaveWorkflow } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyState, Notice, Skeleton } from '@/components/ui/feedback';
import { CheckOption, Select } from '@/components/ui/form';
import { cn } from '@/lib/utils';
import { useTheme } from '@/state/theme';
import type { CheckKey, Product, Verdict } from '@/types/domain';
import { connect, setCondition, setEnabled, START, toGraph, VERDICT, type Result } from './graph';
import { applyPreset, PRESETS, signature, toDraft, toInput, type Draft } from './pipeline';

const CHECK_ICON: Record<CheckKey, string> = { api: 'API', ui: 'UI', performance: 'PERF', security: 'SEC', deployment: 'DEP' };

type Look = { label: string; tone: BadgeTone; ring: string };
function look(s: Draft): Look {
  if (!s.enabled) return { label: 'Off', tone: 'neutral', ring: 'opacity-60' };
  if (s.state === 'running') return { label: 'Running', tone: 'info', ring: 'border-primary ring-2 ring-primary/20' };
  if (s.state === 'done') return { label: 'Done', tone: 'success', ring: 'border-success/60' };
  if (s.state === 'failed') return { label: 'Failed', tone: 'danger', ring: 'border-danger ring-2 ring-danger/15' };
  if (s.state === 'blocked') return { label: 'Approval', tone: 'warning', ring: 'border-warning/70' };
  if (s.state === 'skipped' || s.state === 'cancelled') return { label: 'Skipped', tone: 'neutral', ring: 'opacity-70' };
  if (s.state === 'waiting') return { label: 'Waiting', tone: 'neutral', ring: '' };
  return { label: 'Ready', tone: 'primary', ring: '' };
}

const dot = '!h-3 !w-3 !border-2 !border-card';

type CheckData = { step: Draft; editable: boolean };
const CheckNode = memo(function CheckNode({ data, selected }: NodeProps<Node<CheckData, 'check'>>) {
  const s = data.step;
  const l = look(s);
  return (
    <div
      className={cn(
        'relative w-[236px] rounded-xl border bg-card shadow-card transition-shadow hover:shadow-pop',
        l.ring,
        selected && 'border-primary ring-2 ring-primary/40',
      )}
    >
      <Handle type="target" position={Position.Left} isConnectable={data.editable} className={cn(dot, '!bg-muted-foreground')} />
      <div className="flex items-center gap-3 px-3.5 py-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-[10px] font-bold tracking-wide text-primary">
          {CHECK_ICON[s.capability]}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold leading-tight">{s.label}</div>
          <div className="mt-1 flex items-center gap-1.5">
            <Badge tone={l.tone}>
              {s.state === 'running' && s.enabled && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
              {l.label}
            </Badge>
            {s.manual && s.enabled && s.state !== 'blocked' && <Badge tone="warning">Approval</Badge>}
          </div>
        </div>
      </div>
      {/* Two exits, like an If node: continue on pass, or on not-pass. */}
      <Handle id="passed" type="source" position={Position.Right} style={{ top: '34%' }} isConnectable={data.editable && s.enabled} className={cn(dot, '!bg-success')} />
      <Handle id="not-passed" type="source" position={Position.Right} style={{ top: '68%' }} isConnectable={data.editable && s.enabled} className={cn(dot, '!bg-danger')} />
      <Check className="pointer-events-none absolute -right-[7px] top-[34%] h-2 w-2 -translate-y-1/2 text-white" aria-hidden />
      <X className="pointer-events-none absolute -right-[7px] top-[68%] h-2 w-2 -translate-y-1/2 text-white" aria-hidden />
    </div>
  );
});

const StartNode = memo(function StartNode({ data }: NodeProps<Node<{ editable: boolean }, 'start'>>) {
  return (
    <div className="flex items-center gap-2 rounded-full border bg-card px-4 py-2 text-sm font-semibold shadow-card">
      <Play className="h-3.5 w-3.5 text-primary" aria-hidden /> Start
      <Handle type="source" position={Position.Right} isConnectable={data.editable} className={cn(dot, '!bg-primary')} />
    </div>
  );
});

const VERDICT_LOOK: Record<Verdict, { label: string; className: string }> = {
  pass: { label: 'PASS', className: 'text-success' },
  fail: { label: 'FAIL', className: 'text-danger' },
  inconclusive: { label: 'INCONCLUSIVE', className: 'text-warning' },
};
const VerdictNode = memo(function VerdictNode({ data }: NodeProps<Node<{ verdict: Verdict | null }, 'verdict'>>) {
  const v = data.verdict ? VERDICT_LOOK[data.verdict] : null;
  return (
    <div className="flex items-center gap-2 rounded-xl border bg-card px-4 py-3 shadow-card">
      <Handle type="target" position={Position.Left} isConnectable={false} className={cn(dot, '!bg-muted-foreground')} />
      <Scale className="h-4 w-4 text-primary" aria-hidden />
      <div className="leading-tight">
        <div className="text-sm font-semibold">Verdict</div>
        <div className={cn('text-[11px] font-medium', v?.className ?? 'text-muted-foreground')}>{v?.label ?? '—'}</div>
      </div>
    </div>
  );
});

const nodeTypes = { check: CheckNode, start: StartNode, verdict: VerdictNode };

const EDGE_COLOR: Record<Result | 'always' | 'fixed', string> = {
  passed: 'hsl(var(--success))',
  'not-passed': 'hsl(var(--danger))',
  always: 'hsl(var(--muted-foreground) / 0.7)',
  fixed: 'hsl(var(--muted-foreground) / 0.35)',
};

/** The workflow of a product's latest assessment, drawn as a flow. Same engine as before: nothing is only a picture. */
export function WorkflowPanel() {
  const products = useProducts();
  const items = (products.data?.data ?? []).filter((p) => p.assessment && p.status === 'ready');
  const [id, setId] = useState('');
  const product = items.find((p) => p.id === id) ?? items[0];

  if (products.isPending) return <Skeleton className="m-6 h-64" />;
  if (!product)
    return <EmptyState className="h-full" icon={Flag} title="No product yet" />;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <Editor
        key={`${product.assessment!.id}:${JSON.stringify(product.assessment!.workflow)}`}
        product={product}
        picker={
          <Select aria-label="Product" value={product.id} onChange={(e) => setId(e.target.value)} className="h-8 w-auto min-w-[180px] text-xs">
            {items.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        }
      />
    </div>
  );
}

function Editor({ product, picker }: { product: Product; picker: React.ReactNode }) {
  const a = product.assessment!;
  const { theme } = useTheme();
  const canEdit = useCanEdit();
  const save = useSaveWorkflow();
  const reset = useResetWorkflow();
  const [steps, setSteps] = useState<Draft[]>(() => toDraft(a.workflow));
  const [selected, setSelected] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const editable = canEdit && !a.stopped;
  const dirty = signature(steps) !== signature(toDraft(a.workflow));
  const error = save.isError ? save.error : reset.isError ? reset.error : null;
  const verdict = a.report?.status === 'done' ? a.report.verdict : null;

  const apply = (r: ReturnType<typeof connect>) => {
    if (r.ok) {
      setProblem(null);
      setSteps(r.steps);
    } else setProblem(r.reason);
  };

  const graph = useMemo(() => toGraph(steps), [steps]);
  const nodes = useMemo<Node[]>(
    () =>
      graph.nodes.map((n) => ({
        id: n.id,
        type: n.type,
        position: n.position,
        draggable: false,
        deletable: false,
        selected: n.id === selected,
        data: n.type === 'check' ? { step: n.step, editable } : n.type === 'start' ? { editable } : { verdict },
      })),
    [graph, selected, editable, verdict],
  );
  const edges = useMemo<Edge[]>(
    () =>
      graph.edges.map((e) => {
        const color = EDGE_COLOR[e.fixed ? 'fixed' : (e.result ?? 'always')];
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          sourceHandle: e.result ?? null,
          type: 'smoothstep',
          deletable: Boolean(e.result),
          focusable: Boolean(e.result),
          markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
          style: { stroke: color, strokeWidth: e.fixed ? 1.5 : 2, strokeDasharray: e.fixed ? '5 5' : undefined },
        };
      }),
    [graph],
  );

  const step = steps.find((s) => s.capability === selected);
  const layoutKey = steps.map((s) => `${s.capability}${s.enabled ? 1 : 0}${s.runIf ? s.runIf.after + s.runIf.result : ''}`).join('|');

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b bg-card px-4 py-2">
        {picker}
        {editable && (
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Layouts">
            {PRESETS.map((p) => (
              <Button key={p.id} variant="outline" size="sm" title={p.hint} onClick={() => { setProblem(null); setSteps(applyPreset(steps, p.id)); }}>
                {p.name}
              </Button>
            ))}
          </div>
        )}
        <div className="ml-auto flex items-center gap-2">
          <Link to={`/agent-studio?mode=live&assessment=${encodeURIComponent(a.id)}`} className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
            <Radio className="h-3.5 w-3.5" aria-hidden /> Live
          </Link>
          {editable && (
            <>
              <Button variant="outline" size="sm" disabled={reset.isPending} onClick={() => reset.mutate(a.id)}>
                <RotateCcw /> Default
              </Button>
              <Button size="sm" disabled={!dirty || save.isPending} onClick={() => save.mutate({ assessmentId: a.id, steps: toInput(steps) })}>
                {save.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save
              </Button>
            </>
          )}
        </div>
      </div>

      {(problem || error) && <Notice tone={error ? 'danger' : 'warning'} title={error ? describeError(error).message : problem!} className="mx-4 mt-3" />}

      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1">
          <ReactFlowProvider>
            <ReactFlow
              key={layoutKey}
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              colorMode={theme}
              fitView
              fitViewOptions={{ padding: 0.25, maxZoom: 1 }}
              minZoom={0.4}
              nodesDraggable={false}
              nodesConnectable={editable}
              deleteKeyCode={editable ? ['Backspace', 'Delete'] : null}
              onNodeClick={(_, n) => setSelected(n.id === START || n.id === VERDICT ? null : n.id)}
              onPaneClick={() => setSelected(null)}
              onConnect={(c) => c.source && c.target && apply(connect(steps, c.source, c.sourceHandle, c.target))}
              onEdgesDelete={(deleted) => {
                let next = steps;
                for (const e of deleted) {
                  const r = setCondition(next, e.target as CheckKey, null);
                  if (r.ok) next = r.steps;
                }
                setSteps(next);
              }}
              aria-label="Workflow"
            >
              <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="hsl(var(--muted-foreground) / 0.25)" />
              <Controls position="bottom-left" showInteractive={false} />
            </ReactFlow>
          </ReactFlowProvider>
        </div>

        <aside aria-label="Step" className="hidden w-72 shrink-0 space-y-4 overflow-y-auto border-l bg-card p-4 md:block">
          {step ? (
            <>
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">{step.label}</h2>
                <Badge tone={look(step).tone}>{look(step).label}</Badge>
              </div>
              {step.reason && <p className="text-xs text-muted-foreground">{step.reason}</p>}
              <CheckOption
                checked={step.enabled}
                disabled={!editable || step.locked}
                onChange={(v) => { setProblem(null); setSteps(setEnabled(steps, step.capability, v)); }}
                label="On"
              />
              <label className="block space-y-1.5 text-xs font-medium text-muted-foreground">
                Runs
                <Select
                  value={step.runIf ? `${step.runIf.after}:${step.runIf.result}` : ''}
                  disabled={!editable || step.locked || !step.enabled}
                  onChange={(e) => {
                    const [after, result] = e.target.value.split(':');
                    apply(setCondition(steps, step.capability, e.target.value ? { after: after as CheckKey, result: result as Result } : null));
                  }}
                  className="h-8 text-xs font-normal text-foreground"
                >
                  <option value="">Always</option>
                  {steps
                    .filter((x) => x.capability !== step.capability && x.enabled)
                    .flatMap((x) => [
                      <option key={`${x.capability}:passed`} value={`${x.capability}:passed`}>
                        If {x.label} passed
                      </option>,
                      <option key={`${x.capability}:not-passed`} value={`${x.capability}:not-passed`}>
                        If {x.label} did not pass
                      </option>,
                    ])}
                </Select>
              </label>
              {step.manual && step.enabled && <Badge tone="warning">Needs approval</Badge>}
              {step.locked && <p className="text-xs text-muted-foreground">Already ran.</p>}
            </>
          ) : (
            <ul className="space-y-2 text-xs text-muted-foreground">
              <li className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-success" /> Pass: next step runs if it passed
              </li>
              <li className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-danger" /> Fail: next step runs if it did not
              </li>
              <li className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-full bg-primary" /> Start: always runs
              </li>
            </ul>
          )}
        </aside>
      </div>
    </>
  );
}
