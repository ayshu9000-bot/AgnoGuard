import { useState } from 'react';
import { ReactFlowProvider } from '@xyflow/react';
import { cn } from '@/lib/utils';
import { BuilderToolbar } from './BuilderToolbar';
import { IssuesContext, useComputedIssues } from './issues';
import { NodeInspector } from './NodeInspector';
import { NodeLibrary } from './NodeLibrary';
import { WorkflowCanvas } from './WorkflowCanvas';

export function WorkflowBuilder() {
  return (
    <ReactFlowProvider>
      <BuilderLayout />
    </ReactFlowProvider>
  );
}

function BuilderLayout() {
  const issues = useComputedIssues();
  const [libraryOpen, setLibraryOpen] = useState(false);

  return (
    <IssuesContext.Provider value={issues}>
      <div className="relative flex h-full min-h-0">
        <NodeLibrary
          className={cn(
            'lg:static lg:flex lg:shadow-none',
            libraryOpen ? 'absolute inset-y-0 left-0 z-20 flex shadow-pop' : 'hidden',
          )}
        />
        <div className="flex min-w-0 flex-1 flex-col">
          <BuilderToolbar onToggleLibrary={() => setLibraryOpen((o) => !o)} />
          <div className="relative min-h-0 flex-1">
            <WorkflowCanvas />
          </div>
        </div>
        <NodeInspector />
      </div>
    </IssuesContext.Provider>
  );
}
