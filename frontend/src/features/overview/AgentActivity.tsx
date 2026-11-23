import { Bot } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { QueryState } from '@/components/shared/QueryState';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { AgentStateBadge } from '@/components/ui/status';
import type { AgentSummary } from '@/types/domain';
import { useNow } from '@/lib/hooks';
import { durationBetween } from '@/lib/utils';

const ORDER = { running: 0, unhealthy: 1, idle: 2, disabled: 3 } as const;

export function AgentActivity({ query }: { query: UseQueryResult<Sourced<AgentSummary[]>, Error> }) {
  const now = useNow(1000, query.data?.data.some((a) => a.state === 'running') ?? false);

  return (
    <Card className="flex flex-col">
      <CardHeader
        title="Agent activity"
        description="Registered agents and what they are working on now."
        info="Agent states are reported by the AgnoGuard orchestrator. The interface never infers or animates activity on its own."
      />
      <QueryState
        query={query}
        isEmpty={(agents) => agents.length === 0}
        empty={
          <EmptyState
            icon={Bot}
            title="No agents registered"
            description="Agents defined in the AgnoGuard backend will appear here with their current objective."
          />
        }
      >
        {(agents) => (
          <ul className="divide-y">
            {[...agents]
              .sort((a, b) => ORDER[a.state] - ORDER[b.state])
              .map((agent) => (
                <li key={agent.id} className="flex items-start gap-3 px-4 py-3">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                    <Bot className="h-4 w-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium">{agent.name}</span>
                      <AgentStateBadge state={agent.state} />
                    </div>
                    <p className="mt-0.5 truncate text-sm text-muted-foreground">
                      {agent.currentObjective ?? 'No active objective'}
                    </p>
                    {(agent.productName || agent.lastEvent) && (
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {[agent.assessmentId, agent.productName].filter(Boolean).join(' · ')}
                        {agent.lastEvent && (
                          <>
                            {agent.productName ? ' — ' : ''}
                            <span className="font-mono">{agent.lastEvent}</span>
                          </>
                        )}
                      </p>
                    )}
                  </div>
                  {agent.state === 'running' && agent.startedAt && (
                    <span className="shrink-0 font-mono text-xs tabular-nums text-muted-foreground" title="Execution duration">
                      {durationBetween(agent.startedAt, null, now)}
                    </span>
                  )}
                </li>
              ))}
          </ul>
        )}
      </QueryState>
    </Card>
  );
}
