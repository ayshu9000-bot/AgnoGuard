import { AlertCircle, AlertTriangle, CheckCircle2, Copy, ShieldCheck, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Field, Input, Textarea } from '@/components/ui/form';
import { cn } from '@/lib/utils';
import { KIND_VISUALS } from '../components/nodeVisuals';
import { CONNECTION_RULES, KIND_LABELS } from '../workflow/rules';
import { NODE_KINDS, type AgnoNode } from '../workflow/types';
import { AgentForm, ApprovalForm, ConditionForm, EvidenceForm, McpForm, PolicyForm, Section, ToolForm } from './ConfigForms';
import { useWorkflowIssues } from './issues';
import { useBuilderStore } from './store';

export function NodeInspector({ className }: { className?: string }) {
  const node = useBuilderStore((s) => s.nodes.find((n) => n.id === s.selectedNodeId));
  return (
    <aside
      aria-label="Configuration inspector"
      className={cn(
        'flex-col border-l bg-card',
        node ? 'absolute inset-y-0 right-0 z-20 flex w-[340px] max-w-full shadow-pop lg:static lg:shadow-none' : 'hidden lg:flex lg:w-[340px]',
        className,
      )}
    >
      {node ? <NodeDetails node={node} /> : <WorkflowSummary />}
    </aside>
  );
}

function NodeDetails({ node }: { node: AgnoNode }) {
  const updateNodeMeta = useBuilderStore((s) => s.updateNodeMeta);
  const updateConfig = useBuilderStore((s) => s.updateConfig);
  const duplicateNode = useBuilderStore((s) => s.duplicateNode);
  const removeNode = useBuilderStore((s) => s.removeNode);
  const selectNode = useBuilderStore((s) => s.selectNode);
  const issues = useWorkflowIssues().filter((i) => i.nodeId === node.id);
  const { data } = node;
  const visual = KIND_VISUALS[data.kind];
  const Icon = visual.icon;

  const form = (() => {
    switch (data.kind) {
      case 'agent':
        return <AgentForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'tool':
        return <ToolForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'mcp':
        return <McpForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'condition':
        return <ConditionForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'approval':
        return <ApprovalForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'evidence':
        return <EvidenceForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
      case 'policy':
        return <PolicyForm config={data.config} onChange={(c) => updateConfig(node.id, c)} />;
    }
  })();

  return (
    <>
      <header className="flex items-center gap-2.5 border-b px-4 py-3">
        <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-md', visual.iconClass)}>
          <Icon className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">{KIND_LABELS[data.kind]}</div>
          <div className="truncate text-sm font-semibold">{data.label || 'Untitled'}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={() => selectNode(null)} aria-label="Close inspector">
          <X />
        </Button>
      </header>

      <div className="flex-1 space-y-6 overflow-y-auto p-4">
        {issues.length > 0 && (
          <ul className="space-y-1.5" aria-label="Issues for this node">
            {issues.map((issue) => (
              <li
                key={issue.id}
                className={cn(
                  'flex items-start gap-2 rounded-md border px-2.5 py-2 text-xs',
                  issue.severity === 'error' ? 'border-danger/30 bg-danger/5' : 'border-warning/30 bg-warning/5',
                )}
              >
                {issue.severity === 'error' ? (
                  <AlertCircle className="mt-px h-3.5 w-3.5 shrink-0 text-danger" aria-hidden />
                ) : (
                  <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0 text-warning" aria-hidden />
                )}
                {issue.message}
              </li>
            ))}
          </ul>
        )}

        <Section title="General">
          <Field label="Name">
            {(id) => <Input id={id} value={data.label} maxLength={120} onChange={(e) => updateNodeMeta(node.id, { label: e.target.value })} />}
          </Field>
          <Field label="Description">
            {(id) => (
              <Textarea
                id={id}
                rows={2}
                maxLength={1000}
                value={data.description}
                onChange={(e) => updateNodeMeta(node.id, { description: e.target.value })}
              />
            )}
          </Field>
        </Section>

        {form}
      </div>

      <footer className="flex items-center gap-2 border-t px-4 py-3">
        <Button variant="outline" size="sm" onClick={() => duplicateNode(node.id)}>
          <Copy /> Duplicate
        </Button>
        <Button variant="ghost" size="sm" className="ml-auto text-danger hover:bg-danger/10 hover:text-danger" onClick={() => removeNode(node.id)}>
          <Trash2 /> Delete
        </Button>
      </footer>
    </>
  );
}

function WorkflowSummary() {
  const nodes = useBuilderStore((s) => s.nodes);
  const edges = useBuilderStore((s) => s.edges);
  const issues = useWorkflowIssues();
  const errors = issues.filter((i) => i.severity === 'error').length;
  const count = (kinds: string[]) => nodes.filter((n) => kinds.includes(n.data.kind)).length;

  const stats = [
    { label: 'Agents', value: count(['agent']) },
    { label: 'Tools & MCP', value: count(['tool', 'mcp']) },
    { label: 'Logic', value: count(['condition', 'approval']) },
    { label: 'Connections', value: edges.length },
  ];

  return (
    <>
      <header className="border-b px-4 py-3">
        <h2 className="text-sm font-semibold">Workflow</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Select a node to configure it.</p>
      </header>
      <div className="flex-1 space-y-6 overflow-y-auto p-4">
        <dl className="grid grid-cols-2 gap-2">
          {stats.map((s) => (
            <div key={s.label} className="rounded-md border px-3 py-2">
              <dt className="text-[11px] text-muted-foreground">{s.label}</dt>
              <dd className="text-lg font-semibold tabular-nums">{s.value}</dd>
            </div>
          ))}
        </dl>

        <div
          className={cn(
            'flex items-start gap-2 rounded-md border px-3 py-2 text-xs',
            errors ? 'border-danger/30 bg-danger/5' : 'border-success/30 bg-success/5',
          )}
        >
          {errors ? (
            <AlertCircle className="mt-px h-3.5 w-3.5 shrink-0 text-danger" aria-hidden />
          ) : (
            <CheckCircle2 className="mt-px h-3.5 w-3.5 shrink-0 text-success" aria-hidden />
          )}
          {errors ? `${errors} error${errors === 1 ? '' : 's'} must be fixed before saving.` : 'No blocking errors. Ready to save.'}
        </div>

        <Section title="Connection rules" info="The canvas rejects connections that break these rules and explains why.">
          <ul className="space-y-1.5 text-xs">
            {NODE_KINDS.filter((k) => CONNECTION_RULES[k].length > 0).map((k) => (
              <li key={k} className="flex gap-1.5">
                <span className="shrink-0 font-medium">{KIND_LABELS[k]}</span>
                <span className="text-muted-foreground">→ {CONNECTION_RULES[k].map((t) => KIND_LABELS[t]).join(', ')}</span>
              </li>
            ))}
            <li className="text-muted-foreground">MCP servers and the Policy engine have no outgoing connections. Loops are not allowed.</li>
          </ul>
        </Section>

        <Section title="Safety guarantees">
          <ul className="space-y-2 text-xs text-muted-foreground">
            {[
              'Agents can only hold permissions allowed for their role.',
              'Sensitive permissions require an Approval gate upstream.',
              'Missing evidence or a failed tool can never produce PASS.',
              'A workflow is a definition. Only the AgnoGuard orchestrator executes approved workflows — nothing runs in the browser.',
            ].map((text) => (
              <li key={text} className="flex gap-2">
                <ShieldCheck className="mt-px h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
                {text}
              </li>
            ))}
          </ul>
        </Section>
      </div>
    </>
  );
}
