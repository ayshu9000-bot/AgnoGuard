import { useSearchParams } from 'react-router-dom';
import { ChevronRight, History, Loader2 } from 'lucide-react';
import { useAgentRunList, useAgents } from '@/api/queries';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge } from '@/components/ui/badge';
import { Card, CardHeader } from '@/components/ui/card';
import { EmptyState, ErrorState, Skeleton } from '@/components/ui/feedback';
import { Select } from '@/components/ui/form';
import { cn, formatDateTime, formatRelative } from '@/lib/utils';
import { RunDetail } from './RunDetail';
import { formatMs, isActive, STATUS, STATUSES } from './runs';
import { StartRun } from './StartRun';

/** Start an agent, and watch every run: history, current state, output, errors and tool calls. */
export function RunsView() {
  const [params, setParams] = useSearchParams();
  const selected = params.get('run');
  const agentFilter = params.get('ragent') ?? '';
  const statusFilter = params.get('rstatus') ?? '';
  const agents = useAgents();
  const runs = useAgentRunList({ agentId: agentFilter || undefined, status: statusFilter || undefined, limit: 50 });

  const set = (key: string, value: string | null) =>
    setParams(
      (p) => {
        if (value) p.set(key, value);
        else p.delete(key);
        return p;
      },
      { replace: true },
    );

  return (
    <div className="relative flex h-full min-h-0">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[900px] space-y-6 p-6">
          <EditOnly>
            <StartRun onStarted={(id) => set('run', id)} />
          </EditOnly>

          <Card>
            <CardHeader
              title="History"
              actions={
                <div className="flex items-center gap-2">
                  <Select aria-label="Agent" value={agentFilter} onChange={(e) => set('ragent', e.target.value || null)} className="h-8 w-auto text-xs">
                    <option value="">All agents</option>
                    {(agents.data?.data ?? []).map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </Select>
                  <Select aria-label="Status" value={statusFilter} onChange={(e) => set('rstatus', e.target.value || null)} className="h-8 w-auto text-xs">
                    <option value="">Any status</option>
                    {STATUSES.map((s) => (
                      <option key={s} value={s}>
                        {STATUS[s].label}
                      </option>
                    ))}
                  </Select>
                </div>
              }
            />
            {runs.isPending ? (
              <div className="p-4">
                <Skeleton className="h-16 w-full" />
              </div>
            ) : runs.isError ? (
              <div className="p-4">
                <ErrorState error={runs.error} compact onRetry={() => void runs.refetch()} />
              </div>
            ) : runs.data.items.length === 0 ? (
              <EmptyState icon={History} title={agentFilter || statusFilter ? 'No match' : 'No runs yet'} className="py-8" />
            ) : (
              <ul className="divide-y" aria-label="Runs">
                {runs.data.items.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      onClick={() => set('run', r.id === selected ? null : r.id)}
                      aria-pressed={r.id === selected}
                      className={cn('flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-muted/40', r.id === selected && 'bg-muted/50')}
                    >
                      <Badge tone={STATUS[r.status].tone} className="w-[92px] justify-center">
                        {isActive(r.status) && r.status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
                        {STATUS[r.status].label}
                      </Badge>
                      <span className="w-36 shrink-0 truncate font-medium">{r.agentName}</span>
                      <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">{r.error ?? r.summary ?? r.productName ?? ''}</span>
                      <span className="hidden w-16 shrink-0 text-right font-mono text-[11px] tabular-nums text-muted-foreground sm:inline">{formatMs(r.durationMs)}</span>
                      <span className="shrink-0 text-xs text-muted-foreground" title={formatDateTime(r.createdAt)}>
                        {formatRelative(r.createdAt)}
                      </span>
                      <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {runs.data && runs.data.total > runs.data.items.length && (
              <p className="border-t px-4 py-2 text-xs text-muted-foreground">Showing the latest {runs.data.items.length} of {runs.data.total}.</p>
            )}
          </Card>
        </div>
      </div>

      {selected && (
        <aside aria-label="Run details" className="absolute inset-0 z-20 bg-card lg:static lg:inset-auto lg:z-auto lg:w-[26rem] lg:shrink-0 lg:border-l">
          <RunDetail key={selected} runId={selected} onClose={() => set('run', null)} />
        </aside>
      )}
    </div>
  );
}
