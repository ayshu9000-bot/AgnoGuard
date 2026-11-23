import { Bot, ShieldCheck } from 'lucide-react';
import { useAgents } from '@/api/queries';
import { QueryState } from '@/components/shared/QueryState';
import { Badge } from '@/components/ui/badge';
import { EmptyState } from '@/components/ui/feedback';
import { AgentStateBadge } from '@/components/ui/status';
import type { AgentSummary } from '@/types/domain';

/** Every agent: built ones, then planned ones inspired by AWS. State comes from the backend. */
export function AgentsPanel() {
  const agents = useAgents();
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-[1100px] space-y-8 p-6">
        <QueryState
          query={agents}
          isEmpty={(items) => items.length === 0}
          empty={<EmptyState icon={Bot} title="No agents" description="None registered." />}
        >
          {(items) => (
            <>
              <Group title="Built" items={items.filter((a) => a.built !== false)} />
              <Group title="Planned · inspired by AWS" items={items.filter((a) => a.built === false)} />
            </>
          )}
        </QueryState>
      </div>
    </div>
  );
}

function Group({ title, items }: { title: string; items: AgentSummary[] }) {
  if (!items.length) return null;
  return (
    <section aria-label={title} className="space-y-3">
      <h2 className="text-sm font-semibold">
        {title} <span className="font-normal text-muted-foreground">· {items.length}</span>
      </h2>
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((a) => (
          <AgentCard key={a.id} agent={a} />
        ))}
      </ul>
    </section>
  );
}

function AgentCard({ agent: a }: { agent: AgentSummary }) {
  const planned = a.built === false;
  return (
    <li className={`flex flex-col gap-2 rounded-lg border bg-card p-4 ${planned ? 'border-dashed' : ''}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
            <Bot className="h-4 w-4" aria-hidden />
          </span>
          <span className="truncate text-sm font-medium">{a.name}</span>
        </div>
        {planned ? <Badge tone="neutral">Planned</Badge> : <AgentStateBadge state={a.state} />}
      </div>
      <p className="text-sm">{a.summary}</p>
      <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
        <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden /> {a.rule}
      </p>
      <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 text-xs text-muted-foreground">
        {a.inspiredBy && <span>Like {a.inspiredBy}</span>}
        {!planned && <span>{a.usesAi ? 'Uses AI' : 'No AI'}</span>}
        {a.state === 'running' && a.currentObjective && (
          <span className="text-foreground">
            {a.currentObjective}
            {a.productName ? ` · ${a.productName}` : ''}
          </span>
        )}
        {!planned && a.state === 'disabled' && a.lastEvent && <span className="text-warning">{a.lastEvent}</span>}
      </div>
    </li>
  );
}
