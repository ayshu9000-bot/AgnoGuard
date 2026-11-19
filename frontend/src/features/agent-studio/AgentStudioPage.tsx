import { useSearchParams } from 'react-router-dom';
import { Radio, Workflow } from 'lucide-react';
import { SegmentedControl } from '@/components/ui/segmented-control';
import { InfoTip } from '@/components/ui/tooltip';
import { WorkflowBuilder } from './builder/WorkflowBuilder';
import { LiveExecutionView } from './live/LiveExecutionView';

type Mode = 'builder' | 'live';

const MODES = [
  { value: 'builder', label: 'Workflow Builder', icon: Workflow },
  { value: 'live', label: 'Live Execution', icon: Radio },
] as const;

export function AgentStudioPage() {
  const [params, setParams] = useSearchParams();
  const mode: Mode = params.get('mode') === 'live' ? 'live' : 'builder';

  const setMode = (next: Mode) =>
    setParams(
      (p) => {
        if (next === 'live') p.set('mode', 'live');
        else {
          p.delete('mode');
          p.delete('assessment');
        }
        return p;
      },
      { replace: true },
    );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-3 border-b bg-background px-4 py-2.5">
        <div className="flex items-center gap-1.5">
          <h1 className="text-base font-semibold tracking-tight">Agent Studio</h1>
          <InfoTip label="Agent Studio">
            Design agent workflows as versioned definitions, then follow real executions. Workflows are executed only by the
            AgnoGuard orchestrator after backend validation and approval — never from the browser.
          </InfoTip>
        </div>
        <SegmentedControl ariaLabel="Agent Studio mode" value={mode} onChange={setMode} options={MODES} />
      </div>
      <div className="min-h-0 flex-1">{mode === 'builder' ? <WorkflowBuilder /> : <LiveExecutionView />}</div>
    </div>
  );
}
