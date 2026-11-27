import { Building2, ShieldCheck, FlaskConical, ShieldAlert, Cpu } from 'lucide-react';
import type { OrganizationSummary } from '@/types/command-center';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';

interface ManageOrganizationsModalProps {
  open: boolean;
  onClose: () => void;
  organizations: OrganizationSummary[];
}

export function ManageOrganizationsModal({ open, onClose, organizations }: ManageOrganizationsModalProps) {
  const getOrgIcon = (id: string) => {
    switch (id) {
      case 'qa':
        return <FlaskConical className="size-4 text-info" />;
      case 'security':
        return <ShieldAlert className="size-4 text-warning" />;
      case 'devops':
      default:
        return <Cpu className="size-4 text-primary" />;
    }
  };

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent
        title="Manage Engineering Organizations"
        description="Autonomous workforce organizations and multi-tenant isolation structure"
        className="max-w-2xl"
      >
        <div className="space-y-4 text-xs">
          <div className="rounded-lg border bg-muted/30 p-3.5 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground">
              <Building2 className="size-4 text-primary" />
              <span>Three-Tier Engineering Structure</span>
            </div>
            <p className="text-muted-foreground leading-relaxed">
              AgnoGuard coordinates three distinct engineering organizations around a unified project context. Each organization maintains dedicated subgraphs in the LangGraph Master Orchestrator, ensuring isolated tool execution and independent evidence auditing.
            </p>
          </div>

          <div className="space-y-3">
            {organizations.map((org) => (
              <div key={org.id} className="rounded-lg border p-3 bg-card space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <div className="flex size-7 items-center justify-center rounded border bg-muted/30">
                      {getOrgIcon(org.id)}
                    </div>
                    <div>
                      <h4 className="font-semibold text-foreground text-xs">{org.name}</h4>
                      <span className="text-[10px] text-muted-foreground">ID: {org.id}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge tone={org.health === 'healthy' ? 'success' : 'warning'}>
                      {org.health}
                    </Badge>
                    <span className="text-[11px] text-muted-foreground">
                      {org.enabled_agents_count}/{org.registered_agents_count} Enabled
                    </span>
                  </div>
                </div>

                <p className="text-muted-foreground text-[11px]">{org.description}</p>

                <div>
                  <span className="text-[10px] font-medium text-muted-foreground">Organization Members:</span>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {org.agents.map((ag) => (
                      <span key={ag} className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-foreground">
                        {ag}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="rounded-md border border-primary/20 bg-primary/5 p-3 flex items-start gap-2">
            <ShieldCheck className="size-4 text-primary shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <span className="font-semibold text-foreground text-[11px]">Tenant Isolation & Access Governance</span>
              <p className="text-[10px] text-muted-foreground">
                Organization data, assessments, and execution evidence are strictly partitioned by tenant boundary (<code className="font-mono">organization_id</code>). All agent execution requires verified role permissions.
              </p>
            </div>
          </div>

          <div className="flex justify-end pt-2 border-t">
            <Button size="sm" onClick={onClose}>
              Done
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
