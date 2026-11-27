import { GitBranch, Workflow } from 'lucide-react';
import { useCustomAgents } from '@/api/queries';
import { Badge } from '@/components/ui/badge';
import { Card, CardBody, CardHeader } from '@/components/ui/card';
import { WorkflowPanel } from './WorkflowPanel';

export function WorkflowAssignmentsPanel() {
  const customAgents = useCustomAgents();
  const list = customAgents.data ?? [];

  return (
    <div className="space-y-6">
      <div className="mx-auto max-w-[1280px] px-6 pt-6">
        <Card>
          <CardHeader title="Agent Workflow Assignments & Triggers" />
          <CardBody className="p-0">
            {list.length === 0 ? (
              <div className="flex items-center gap-2 px-4 py-6 text-xs text-muted-foreground">
                <GitBranch className="h-4 w-4" />
                <span>No custom workflow assignments yet. Built-in assessments use the pipeline below.</span>
              </div>
            ) : (
              <div className="divide-y">
                {list.map((ag) => {
                  const wf = (ag.workflow_assignments ?? {}) as { workflows?: string[]; dependencies?: string[]; triggers?: string[] };
                  return (
                    <div key={ag.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                      <div className="flex items-center gap-2">
                        <Workflow className="h-4 w-4 text-muted-foreground" />
                        <span className="font-semibold">{ag.name}</span>
                        <Badge tone="neutral">{ag.organization.toUpperCase()}</Badge>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
                        <span>Triggers: {(wf.triggers ?? ['manual']).join(', ')}</span>
                        {(wf.workflows ?? []).length > 0 && <span>· Workflows: {wf.workflows!.join(', ')}</span>}
                        {(wf.dependencies ?? []).length > 0 && <span>· Depends on: {wf.dependencies!.join(', ')}</span>}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CardBody>
        </Card>
      </div>
      <WorkflowPanel />
    </div>
  );
}
