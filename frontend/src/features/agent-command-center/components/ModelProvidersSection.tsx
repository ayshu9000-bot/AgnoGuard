import { Link } from 'react-router-dom';
import { Bot, Cpu, Settings } from 'lucide-react';
import type { ModelProviderItem } from '@/types/command-center';
import { Card, CardHeader, CardBody } from '@/components/ui/card';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface ModelProvidersSectionProps {
  providers: ModelProviderItem[];
}

export function ModelProvidersSection({ providers }: ModelProvidersSectionProps) {
  const getAvailabilityBadge = (avail: ModelProviderItem['availability']) => {
    const map: Record<ModelProviderItem['availability'], { tone: BadgeTone; label: string }> = {
      operational: { tone: 'success', label: 'Operational' },
      configured: { tone: 'info', label: 'Configured' },
      not_configured: { tone: 'neutral', label: 'Not Configured' },
      down: { tone: 'danger', label: 'Down' },
    };
    const s = map[avail] || map.configured;
    return <Badge tone={s.tone}>{s.label}</Badge>;
  };

  return (
    <Card>
      <CardHeader
        title="Model Providers"
        actions={
          <Link
            to="/settings"
            className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}
          >
            <Settings className="size-3.5 mr-1" />
            <span>AI Settings</span>
          </Link>
        }
      />
      <CardBody>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {providers.map((p) => (
            <div
              key={p.provider_id}
              className={`rounded-lg border p-4 transition-all ${
                p.is_active ? 'border-primary/50 bg-primary/5 ring-1 ring-primary/20' : 'bg-card hover:border-border/80'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  <div className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/40">
                    {p.self_hostable ? <Cpu className="size-4 text-primary" /> : <Bot className="size-4 text-info" />}
                  </div>
                  <div>
                    <h3 className="text-xs font-bold text-foreground leading-tight">{p.provider_name}</h3>
                    <code className="text-[10px] text-muted-foreground">{p.model_identifier}</code>
                  </div>
                </div>
                {p.is_active ? (
                  <Badge tone="primary" className="text-[10px] uppercase tracking-wide">
                    Active Default
                  </Badge>
                ) : (
                  getAvailabilityBadge(p.availability)
                )}
              </div>

              <div className="mt-3 space-y-2 text-xs">
                <div className="flex items-center justify-between text-muted-foreground">
                  <span>Assigned Agents:</span>
                  <span className="font-semibold text-foreground">{p.assigned_agents_count}</span>
                </div>

                {p.assigned_agents.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-1">
                    {p.assigned_agents.map((ag) => (
                      <span
                        key={ag}
                        className="rounded bg-muted/80 px-1.5 py-0.5 text-[10px] font-medium text-foreground"
                      >
                        {ag}
                      </span>
                    ))}
                  </div>
                )}

                <div className="flex items-center justify-between border-t pt-2 text-[11px] text-muted-foreground">
                  <span>Hosting Mode:</span>
                  <span className="font-medium text-foreground">
                    {p.self_hostable ? 'Self-Hostable / Open-Weight' : 'Hosted API'}
                  </span>
                </div>

                {p.license && (
                  <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                    <span>License:</span>
                    <span className="font-medium text-foreground">{p.license}</span>
                  </div>
                )}

                {p.recent_errors.length > 0 && (
                  <div className="rounded bg-danger/10 p-2 text-[11px] text-danger">
                    {p.recent_errors[0]}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      </CardBody>
    </Card>
  );
}
