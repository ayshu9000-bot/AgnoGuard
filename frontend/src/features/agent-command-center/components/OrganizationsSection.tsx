import { Link } from 'react-router-dom';
import { ArrowUpRight } from 'lucide-react';
import type { OrganizationSummary } from '@/types/command-center';
import { Card, CardHeader, CardBody } from '@/components/ui/card';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface OrganizationsSectionProps {
  organizations: OrganizationSummary[];
  onSelectOrg?: (orgId: string) => void;
}

export function OrganizationsSection({ organizations, onSelectOrg }: OrganizationsSectionProps) {

  const getHealthTone = (health: OrganizationSummary['health']): BadgeTone => {
    switch (health) {
      case 'healthy':
        return 'success';
      case 'degraded':
        return 'warning';
      case 'failed':
        return 'danger';
      case 'unknown':
      default:
        return 'neutral';
    }
  };

  const getStudioCategory = (id: string) => {
    if (id === 'qa') return 'testing';
    if (id === 'security') return 'security';
    return 'deployment';
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold tracking-tight">Engineering Organizations</h2>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {organizations.map((org) => (
          <Card key={org.id} className="flex flex-col justify-between">
            <div>
              <CardHeader
                title={org.name}
                className="pb-2.5"
                actions={
                  <Badge tone={getHealthTone(org.health)}>
                    {org.health.toUpperCase()}
                  </Badge>
                }
              />
              <CardBody className="space-y-4 pt-3">
                <div className="grid grid-cols-3 gap-2 rounded-lg border bg-muted/20 p-2.5 text-center">
                  <div>
                    <div className="text-base font-bold text-foreground">{org.registered_agents_count}</div>
                    <div className="text-[10px] text-muted-foreground">Registered</div>
                  </div>
                  <div className="border-x">
                    <div className="text-base font-bold text-success">{org.enabled_agents_count}</div>
                    <div className="text-[10px] text-muted-foreground">Enabled</div>
                  </div>
                  <div>
                    <div className="text-base font-bold text-info">{org.running_agents_count}</div>
                    <div className="text-[10px] text-muted-foreground">Running</div>
                  </div>
                </div>

                <div>
                  <div className="text-[11px] font-medium text-muted-foreground mb-1.5">Registered Agents:</div>
                  <div className="flex flex-wrap gap-1">
                    {org.agents.map((ag) => (
                      <span
                        key={ag}
                        className="inline-flex items-center rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium text-foreground"
                      >
                        {ag}
                      </span>
                    ))}
                  </div>
                </div>

                {org.recent_activity && (
                  <div className="text-[11px] text-muted-foreground">
                    <span className="font-medium text-foreground">Status: </span>
                    {org.recent_activity}
                  </div>
                )}
              </CardBody>
            </div>

            <div className="border-t bg-muted/10 p-3">
              <div className="flex items-center justify-between gap-2">
                {onSelectOrg ? (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-full justify-between"
                    onClick={() => onSelectOrg(org.id)}
                  >
                    <span>View Health Details</span>
                    <ArrowUpRight className="size-3.5" />
                  </Button>
                ) : (
                  <Link
                    to={`/agent-studio?mode=agents&category=${getStudioCategory(org.id)}`}
                    className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'w-full justify-between')}
                  >
                    <span>View in Agent Studio</span>
                    <ArrowUpRight className="size-3.5" />
                  </Link>
                )}
              </div>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
