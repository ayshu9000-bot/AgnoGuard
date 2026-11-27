import { useState, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { HeartPulse, CheckCircle2, AlertTriangle, XCircle, Search, SlidersHorizontal, ArrowUpRight } from 'lucide-react';
import type { AgentHealthItem } from '@/types/command-center';
import { Card, CardHeader, CardBody } from '@/components/ui/card';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface AgentHealthSectionProps {
  agents: AgentHealthItem[];
  selectedOrgFilter?: string | null;
  onClearOrgFilter?: () => void;
}

export function AgentHealthSection({ agents, selectedOrgFilter, onClearOrgFilter }: AgentHealthSectionProps) {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'healthy' | 'degraded' | 'failed' | 'disabled'>('all');

  const filtered = useMemo(() => {
    return agents.filter((a) => {
      if (selectedOrgFilter && !a.organization.toLowerCase().includes(selectedOrgFilter.toLowerCase())) {
        return false;
      }
      if (statusFilter !== 'all' && a.status !== statusFilter) {
        return false;
      }
      if (search.trim()) {
        const q = search.toLowerCase();
        return a.name.toLowerCase().includes(q) || a.agent_id.toLowerCase().includes(q) || a.organization.toLowerCase().includes(q);
      }
      return true;
    });
  }, [agents, selectedOrgFilter, statusFilter, search]);

  const getStatusBadge = (status: AgentHealthItem['status']) => {
    const map: Record<AgentHealthItem['status'], { tone: BadgeTone; label: string; icon: any }> = {
      healthy: { tone: 'success', label: 'Healthy', icon: CheckCircle2 },
      degraded: { tone: 'warning', label: 'Degraded', icon: AlertTriangle },
      failed: { tone: 'danger', label: 'Failed', icon: XCircle },
      disabled: { tone: 'neutral', label: 'Disabled', icon: XCircle },
      idle: { tone: 'primary', label: 'Idle', icon: CheckCircle2 },
      unavailable: { tone: 'danger', label: 'Unavailable', icon: XCircle },
    };
    const s = map[status] || map.healthy;
    const Icon = s.icon;
    return (
      <Badge tone={s.tone} className="gap-1">
        <Icon className="size-3" />
        <span>{s.label}</span>
      </Badge>
    );
  };

  const formatTime = (iso?: string | null) => {
    if (!iso) return <span className="text-muted-foreground">Not reported</span>;
    try {
      const d = new Date(iso);
      return d.toLocaleDateString([], { month: 'short', day: 'numeric' }) + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch {
      return iso;
    }
  };

  return (
    <Card>
      <CardHeader
        title="Agent Health"
        actions={
          <div className="flex items-center gap-2">
            {selectedOrgFilter && (
              <Button variant="ghost" size="sm" onClick={onClearOrgFilter} className="h-7 text-xs">
                <span>Clear Org Filter ({selectedOrgFilter})</span>
              </Button>
            )}
            <Badge tone="neutral">{filtered.length} of {agents.length} agents</Badge>
          </div>
        }
      />
      <CardBody className="space-y-3">
        {/* Search & Status Filters */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="relative min-w-[200px] flex-1 max-w-sm">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search agents or organizations..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="h-8 w-full rounded-md border border-input bg-background pl-8 pr-3 text-xs placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            />
          </div>

          <div className="flex items-center gap-1.5 overflow-x-auto text-xs">
            <SlidersHorizontal className="size-3.5 text-muted-foreground mr-1" />
            {(['all', 'healthy', 'degraded', 'failed', 'disabled'] as const).map((st) => (
              <button
                key={st}
                onClick={() => setStatusFilter(st)}
                className={`rounded px-2.5 py-1 text-xs font-medium capitalize transition-colors ${
                  statusFilter === st
                    ? 'bg-primary text-primary-foreground shadow-sm'
                    : 'bg-muted/50 text-muted-foreground hover:bg-muted hover:text-foreground'
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>

        {/* Health Table */}
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-left text-xs">
            <thead className="border-b bg-muted/40 text-[11px] font-semibold text-muted-foreground">
              <tr>
                <th className="py-2.5 px-3">Agent</th>
                <th className="py-2.5 px-3">Organization</th>
                <th className="py-2.5 px-3">Health Status</th>
                <th className="py-2.5 px-3">Execution State</th>
                <th className="py-2.5 px-3">Last Heartbeat</th>
                <th className="py-2.5 px-3">Last Success</th>
                <th className="py-2.5 px-3">Diagnostics & Errors</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-muted-foreground">
                    No agents match the selected filters.
                  </td>
                </tr>
              ) : (
                filtered.map((ag) => (
                  <tr key={ag.agent_id} className="hover:bg-muted/20 transition-colors">
                    <td className="py-2.5 px-3 font-medium text-foreground">
                      <div className="flex items-center gap-2">
                        <HeartPulse className="size-3.5 text-muted-foreground" />
                        <div>
                          <div className="font-semibold">{ag.name}</div>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 px-3 text-muted-foreground">
                      <span className="inline-flex items-center rounded bg-muted/60 px-2 py-0.5 text-[11px]">
                        {ag.organization}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      {getStatusBadge(ag.status)}
                    </td>
                    <td className="py-2.5 px-3">
                      <span className="capitalize font-medium text-foreground">
                        {ag.execution_status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                      {formatTime(ag.last_heartbeat)}
                    </td>
                    <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                      {formatTime(ag.last_successful_execution)}
                    </td>
                    <td className="py-2.5 px-3 max-w-[200px]">
                      {ag.recent_errors.length > 0 ? (
                        <span className="text-danger text-[11px] truncate block" title={ag.recent_errors[0]}>
                          {ag.recent_errors[0]}
                        </span>
                      ) : (
                        <span className="text-success text-[11px]">No active issues</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right">
                      <Link
                        to={`/agent-studio?agent=${ag.agent_id}`}
                        className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }), 'h-7 text-xs px-2')}
                      >
                        <span>Config</span>
                        <ArrowUpRight className="size-3 ml-1" />
                      </Link>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </CardBody>
    </Card>
  );
}
