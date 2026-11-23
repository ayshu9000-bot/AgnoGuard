import { useCallback, useEffect, type DragEvent } from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  MiniMap,
  Panel,
  ReactFlow,
  useReactFlow,
} from '@xyflow/react';
import { AlertTriangle, Info, X } from 'lucide-react';
import { useTheme } from '@/state/theme';
import { cn } from '@/lib/utils';
import { KIND_MINIMAP_COLOR } from '../components/nodeVisuals';
import type { AgnoEdge, AgnoNode } from '../workflow/types';
import { IssuesPanel } from './IssuesPanel';
import { NODE_DRAG_MIME } from './NodeLibrary';
import { useBuilderStore } from './store';
import { WorkflowNode } from './WorkflowNode';

const nodeTypes = { agno: WorkflowNode };
const defaultEdgeOptions = { type: 'smoothstep', markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 } };
const NODE_HALF = { x: 116, y: 36 };

export function WorkflowCanvas() {
  const { theme } = useTheme();
  const nodes = useBuilderStore((s) => s.nodes);
  const edges = useBuilderStore((s) => s.edges);
  const onNodesChange = useBuilderStore((s) => s.onNodesChange);
  const onEdgesChange = useBuilderStore((s) => s.onEdgesChange);
  const connect = useBuilderStore((s) => s.connect);
  const addNode = useBuilderStore((s) => s.addNode);
  const selectNode = useBuilderStore((s) => s.selectNode);
  const notice = useBuilderStore((s) => s.notice);
  const dismissNotice = useBuilderStore((s) => s.dismissNotice);
  const issuesOpen = useBuilderStore((s) => s.issuesOpen);
  const { screenToFlowPosition } = useReactFlow();

  // Notices are transient hints (e.g. a rejected connection).
  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(dismissNotice, 5000);
    return () => window.clearTimeout(id);
  }, [notice, dismissNotice]);

  const onDragOver = useCallback((event: DragEvent) => {
    if (!event.dataTransfer.types.includes(NODE_DRAG_MIME)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  const onDrop = useCallback(
    (event: DragEvent) => {
      const templateId = event.dataTransfer.getData(NODE_DRAG_MIME);
      if (!templateId) return;
      event.preventDefault();
      const position = screenToFlowPosition({ x: event.clientX, y: event.clientY });
      addNode(templateId, { x: position.x - NODE_HALF.x, y: position.y - NODE_HALF.y });
    },
    [addNode, screenToFlowPosition],
  );

  return (
    <div className="h-full w-full" data-workflow-canvas>
      <ReactFlow<AgnoNode, AgnoEdge>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        defaultEdgeOptions={defaultEdgeOptions}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={connect}
        onNodeClick={(_, node) => selectNode(node.id)}
        onPaneClick={() => selectNode(null)}
        onDrop={onDrop}
        onDragOver={onDragOver}
        deleteKeyCode={['Backspace', 'Delete']}
        colorMode={theme}
        fitView
        fitViewOptions={{ padding: 0.25, maxZoom: 1 }}
        minZoom={0.25}
        maxZoom={2}
        snapToGrid
        snapGrid={[8, 8]}
        proOptions={{ hideAttribution: false }}
        aria-label="Workflow canvas"
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="hsl(var(--muted-foreground) / 0.35)" />
        <Controls position="bottom-left" showInteractive={false} />
        <MiniMap
          position="bottom-right"
          pannable
          zoomable
          nodeStrokeWidth={2}
          nodeColor={(node) => KIND_MINIMAP_COLOR[(node as AgnoNode).data.kind]}
          maskColor="hsl(var(--background) / 0.6)"
          ariaLabel="Workflow minimap"
        />

        {issuesOpen && (
          <Panel position="top-left">
            <IssuesPanel />
          </Panel>
        )}

        {notice && (
          <Panel position="top-center">
            <div
              role="status"
              className={cn(
                'flex max-w-md items-start gap-2 rounded-lg border bg-card px-3 py-2 text-xs shadow-pop animate-fade-in',
                notice.tone === 'warning' ? 'border-warning/40' : 'border-info/30',
              )}
            >
              {notice.tone === 'warning' ? (
                <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0 text-warning" aria-hidden />
              ) : (
                <Info className="mt-px h-3.5 w-3.5 shrink-0 text-info" aria-hidden />
              )}
              <span className="flex-1">{notice.message}</span>
              <button type="button" onClick={dismissNotice} aria-label="Dismiss" className="text-muted-foreground hover:text-foreground">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </Panel>
        )}

        {nodes.length === 0 && (
          <Panel position="top-center" className="!top-1/3">
            <div className="rounded-lg border border-dashed bg-card/90 px-6 py-5 text-center shadow-card">
              <p className="text-sm font-medium">The canvas is empty</p>
              <p className="mt-1 text-xs text-muted-foreground">Drag a Planning Agent from the library to start a workflow.</p>
            </div>
          </Panel>
        )}
      </ReactFlow>
    </div>
  );
}
