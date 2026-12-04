import { Tabs } from 'antd';
import { useSearchParams } from 'react-router-dom';
import { Bot, History, PlusCircle, Radio, ScrollText, Workflow } from 'lucide-react';
import { PageHeader } from '@/components/layout/PageHeader';
import { AgentsPanel } from './AgentsPanel';
import { AuditLogsPanel } from './AuditLogsPanel';
import { PromptEditorPanel } from './agents/PromptEditorPanel';
import { LiveExecutionView } from './live/LiveExecutionView';
import { RunsView } from './runs/RunsView';
import { WorkflowAssignmentsPanel } from './WorkflowAssignmentsPanel';
import { CreateAgentWizard } from './wizard/CreateAgentWizard';

type Mode = 'agents' | 'create' | 'prompts' | 'workflow' | 'runs' | 'audit' | 'live';

function parseMode(requested: string | null): Mode {
  if (requested === 'create') return 'create';
  if (requested === 'prompts') return 'prompts';
  if (requested === 'workflow' || requested === 'pipeline' || requested === 'builder') return 'workflow';
  if (requested === 'runs') return 'runs';
  if (requested === 'audit') return 'audit';
  if (requested === 'live') return 'live';
  return 'agents';
}

export function AgentStudioPage() {
  const [params, setParams] = useSearchParams();
  // `mode` is what the Live links (Workflow panel, Live view) write; `tab` is what the tabs write.
  const mode = parseMode(params.get('tab') ?? params.get('mode'));

  const setMode = (next: string) => {
    setParams(
      (p) => {
        p.delete('mode');
        if (next === 'agents') p.delete('tab');
        else p.set('tab', next);
        return p;
      },
      { replace: true },
    );
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-6">
      <PageHeader title="Agent Studio" />

      <Tabs
        activeKey={mode}
        onChange={setMode}
        size="small"
        items={[
          {
            key: 'agents',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <Bot className="h-3.5 w-3.5" /> Agent Registry
              </span>
            ),
            children: <AgentsPanel />,
          },
          {
            key: 'create',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <PlusCircle className="h-3.5 w-3.5" /> Create Agent
              </span>
            ),
            children: <CreateAgentWizard />,
          },
          {
            key: 'prompts',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <ScrollText className="h-3.5 w-3.5" /> Prompt Editor
              </span>
            ),
            children: <PromptEditorPanel />,
          },
          {
            key: 'workflow',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <Workflow className="h-3.5 w-3.5" /> Workflows
              </span>
            ),
            children: <WorkflowAssignmentsPanel />,
          },
          {
            key: 'runs',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <History className="h-3.5 w-3.5" /> Execution History
              </span>
            ),
            children: <RunsView />,
          },
          {
            key: 'audit',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <ScrollText className="h-3.5 w-3.5" /> Audit Logs
              </span>
            ),
            children: <AuditLogsPanel />,
          },
          {
            key: 'live',
            label: (
              <span className="inline-flex items-center gap-1.5">
                <Radio className="h-3.5 w-3.5" /> Live
              </span>
            ),
            children: <LiveExecutionView />,
          },
        ]}
      />
    </div>
  );
}
