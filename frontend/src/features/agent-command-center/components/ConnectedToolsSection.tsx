import { CheckCircle2, XCircle, AlertCircle, Clock, Shield, FlaskConical, Cpu, Layers } from 'lucide-react';
import type { EngineeringToolItem } from '@/types/command-center';
import { Card, CardHeader, CardBody } from '@/components/ui/card';
import { Badge, type BadgeTone } from '@/components/ui/badge';

interface ConnectedToolsSectionProps {
  tools: EngineeringToolItem[];
}

export function ConnectedToolsSection({ tools }: ConnectedToolsSectionProps) {
  const groups: Array<{ key: EngineeringToolItem['category']; label: string; icon: any; color: string }> = [
    { key: 'QA', label: 'QA', icon: FlaskConical, color: 'text-info' },
    { key: 'Security', label: 'Security', icon: Shield, color: 'text-warning' },
    { key: 'DevOps', label: 'DevOps', icon: Cpu, color: 'text-primary' },
    { key: 'Shared Infrastructure', label: 'Shared', icon: Layers, color: 'text-accent' },
  ];

  const getResultBadge = (result: EngineeringToolItem['last_execution_result']) => {
    switch (result) {
      case 'passed':
        return (
          <Badge tone="success" className="gap-1">
            <CheckCircle2 className="size-3" />
            <span>Passed</span>
          </Badge>
        );
      case 'failed':
        return (
          <Badge tone="danger" className="gap-1">
            <XCircle className="size-3" />
            <span>Failed</span>
          </Badge>
        );
      case 'error':
        return (
          <Badge tone="danger" className="gap-1">
            <AlertCircle className="size-3" />
            <span>Error</span>
          </Badge>
        );
      case 'running':
        return (
          <Badge tone="info" className="gap-1 animate-pulse">
            <Clock className="size-3" />
            <span>Running</span>
          </Badge>
        );
      case 'not_run':
      default:
        return <Badge tone="neutral">Not Run Yet</Badge>;
    }
  };

  const getAvailabilityBadge = (avail: EngineeringToolItem['availability']) => {
    const tone: BadgeTone = avail === 'operational' || avail === 'available' ? 'success' : avail === 'degraded' ? 'warning' : 'danger';
    return (
      <Badge tone={tone} className="capitalize">
        {avail}
      </Badge>
    );
  };

  const formatLastExec = (iso?: string | null) => {
    if (!iso) return 'No executions recorded';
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
        title="Connected Tools"
        actions={<Badge tone="neutral">{tools.length} Tools</Badge>}
      />
      <CardBody className="space-y-6">
        {groups.map((grp) => {
          const groupTools = tools.filter((t) => t.category === grp.key);
          if (groupTools.length === 0) return null;
          const GroupIcon = grp.icon;

          return (
            <div key={grp.key} className="space-y-3">
              <div className="flex items-center gap-2 border-b pb-1.5">
                <GroupIcon className={`size-4 ${grp.color}`} />
                <h3 className="text-xs font-semibold text-foreground uppercase tracking-wider">{grp.label}</h3>
                <span className="text-[11px] text-muted-foreground">({groupTools.length} tools)</span>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {groupTools.map((t) => (
                  <div
                    key={t.tool_key}
                    className="flex flex-col justify-between rounded-lg border bg-card p-3.5 transition-all hover:border-border/80"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex items-center gap-1.5">
                            <span className="text-xs font-bold text-foreground">{t.name}</span>
                            <code className="rounded bg-muted px-1 py-0.2 text-[10px] text-muted-foreground font-mono">
                              {t.version}
                            </code>
                          </div>
                          <span className="text-[11px] text-muted-foreground">{t.organization}</span>
                        </div>
                        {getAvailabilityBadge(t.availability)}
                      </div>

                      <div className="mt-3 space-y-1.5 text-xs">
                        <div>
                          <span className="text-[11px] text-muted-foreground">Assigned Agents:</span>
                          <div className="flex flex-wrap gap-1 mt-1">
                            {t.assigned_agents.map((ag) => (
                              <span
                                key={ag}
                                className="inline-flex items-center rounded bg-muted/70 px-1.5 py-0.5 text-[10px] font-medium text-foreground"
                              >
                                {ag}
                              </span>
                            ))}
                          </div>
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 border-t pt-2.5 flex items-center justify-between text-xs">
                      <div>
                        <div className="text-[10px] text-muted-foreground">Last Execution:</div>
                        <div className="text-[11px] font-medium text-foreground">{formatLastExec(t.last_execution)}</div>
                      </div>
                      <div>
                        {getResultBadge(t.last_execution_result)}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </CardBody>
    </Card>
  );
}
