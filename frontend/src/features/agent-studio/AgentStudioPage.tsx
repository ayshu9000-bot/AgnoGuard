import { useSearchParams } from 'react-router-dom';
import { Bot, ListOrdered, Radio, Workflow } from 'lucide-react';
import { SegmentedControl } from '@/components/ui/segmented-control';
import { InfoTip } from '@/components/ui/tooltip';
import { AgentsPanel } from './AgentsPanel';
import { WorkflowBuilder } from './builder/WorkflowBuilder';
import { LiveExecutionView } from './live/LiveExecutionView';
import { PipelinePanel } from './PipelinePanel';

type Mode = 'agents' | 'pipeline' | 'builder' | 'live';

const MODES = [
  { value: 'agents', label: 'Agents', icon: Bot },
  { value: 'pipeline', label: 'Pipeline', icon: ListOrdered },
  { value: 'builder', label: 'Workflow Builder', icon: Workflow },
  { value: 'live', label: 'Live Execution', icon: Radio },
] as const;

const PANELS: Record<Mode, () => JSX.Element> = {
  agents: AgentsPanel,
  pipeline: PipelinePanel,
  builder: WorkflowBuilder,
  live: LiveExecutionView,
};

export function AgentStudioPage() {
  const [params, setParams] = useSearchParams();
  const requested = params.get('mode');
  const mode: Mode = requested === 'live' || requested === 'builder' || requested === 'pipeline' ? requested : 'agents';

  const setMode = (next: Mode) =>
    setParams(
      (p) => {
        if (next === 'agents') p.delete('mode');
        else p.set('mode', next);
        if (next !== 'live') p.delete('assessment');
        return p;
      },
      { replace: true },
    );

  const Panel = PANELS[mode];
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b bg-background px-4 py-2.5">
        <div className="flex items-center gap-1.5">
          <h1 className="text-base font-semibold tracking-tight">Agent Studio</h1>
          <InfoTip label="Agent Studio">
            Agents propose. Fixed code checks and decides. Nothing runs from the browser: the orchestrator runs approved workflows only.
          </InfoTip>
        </div>
        <SegmentedControl ariaLabel="Agent Studio mode" value={mode} onChange={setMode} options={MODES} />
      </div>
      <div className="min-h-0 flex-1">
        <Panel />
      </div>
    </div>
  );
}
