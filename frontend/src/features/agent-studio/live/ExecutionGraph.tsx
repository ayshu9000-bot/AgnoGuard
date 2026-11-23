import { memo, useMemo } from 'react';
import { Background, BackgroundVariant, Controls, Panel, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import { RUN_STATUS_META } from '@/components/ui/status';
import { useNow } from '@/lib/hooks';
import { durationBetween } from '@/lib/utils';
import { useTheme } from '@/state/theme';
import { NodeChip, NodeShell } from '../components/NodeShell';
import { ROLE_META } from '../workflow/catalog';
import { hasInput, hasOutput } from '../workflow/rules';
import type { AgentRole, NodeKind } from '../workflow/types';
import { layoutGraph } from './layout';
import type { ExecutionState, NodeRuntime } from './reducer';

type ExecNodeData = {
  label: string;
  kind: NodeKind;
  role?: AgentRole;
  runtime: NodeRuntime | undefined;
  toolCalls: { total: number; running: number; failed: number };
  findings: number;
};
type ExecNode = Node<ExecNodeData, 'exec'>;

const ExecutionNode = memo(function ExecutionNode({ data, selected }: NodeProps<ExecNode>) {
  const runtime = data.runtime;
  const status = runtime?.status ?? 'pending';
  const isActive = status === 'running' || status === 'planning' || status === 'awaiting_approval';
  const now = useNow(1000, isActive);
  const tone = status === 'completed' ? 'success' : status === 'failed' ? 'danger' : status === 'awaiting_approval' || status === 'inconclusive' ? 'warning' : 'neutral';

  return (
    <NodeShell
      kind={data.kind}
      title={data.label}
      subtitle={data.role ? ROLE_META[data.role].label : undefined}
      selected={selected}
      hasInput={hasInput(data.kind)}
      hasOutput={hasOutput(data.kind)}
      connectable={false}
      status={status}
      muted={status === 'pending'}
      footer={
        <>
          <NodeChip tone={tone}>{RUN_STATUS_META[status].label}</NodeChip>
          {runtime?.startedAt && <NodeChip>{durationBetween(runtime.startedAt, runtime.finishedAt, now)}</NodeChip>}
          {runtime && runtime.attempts > 1 && <NodeChip tone="warning">attempt {runtime.attempts}</NodeChip>}
          {data.toolCalls.total > 0 && (
            <NodeChip tone={data.toolCalls.failed ? 'danger' : 'neutral'}>
              {data.toolCalls.total} tool call{data.toolCalls.total === 1 ? '' : 's'}
              {data.toolCalls.running ? ` · ${data.toolCalls.running} active` : ''}
            </NodeChip>
          )}
          {data.findings > 0 && (
            <NodeChip tone="warning">
              {data.findings} finding{data.findings === 1 ? '' : 's'}
            </NodeChip>
          )}
        </>
      }
    />
  );
});

const nodeTypes = { exec: ExecutionNode };

interface ExecutionGraphProps {
  state: ExecutionState;
  selectedNodeId: string | null;
  onSelect: (nodeId: string | null) => void;
}

export function ExecutionGraph({ state, selectedNodeId, onSelect }: ExecutionGraphProps) {
  const { theme } = useTheme();
  const graph = state.graph;

  const positions = useMemo(() => (graph ? layoutGraph(graph.nodes, graph.edges) : {}), [graph]);

  const nodes = useMemo<ExecNode[]>(() => {
    if (!graph) return [];
    const counts: Record<string, ExecNodeData['toolCalls']> = {};
    for (const call of Object.values(state.toolCalls)) {
      const c = (counts[call.nodeId] ??= { total: 0, running: 0, failed: 0 });
      c.total += 1;
      if (call.outcome === 'running') c.running += 1;
      if (call.outcome === 'failed') c.failed += 1;
    }
    return graph.nodes.map((n) => ({
      id: n.id,
      type: 'exec' as const,
      position: positions[n.id] ?? { x: 0, y: 0 },
      data: {
        label: n.label,
        kind: n.kind,
        role: n.role,
        runtime: state.nodes[n.id],
        toolCalls: counts[n.id] ?? { total: 0, running: 0, failed: 0 },
        findings: state.findings.filter((f) => f.nodeId === n.id).length,
      },
      selected: n.id === selectedNodeId,
      draggable: false,
      connectable: false,
    }));
  }, [graph, positions, state.nodes, state.toolCalls, state.findings, selectedNodeId]);

  // An edge is drawn as "traversed" only if the orchestrator reported a handoff along it.
  const edges = useMemo<Edge[]>(() => {
    if (!graph) return [];
    const traversed = new Set(state.handoffs.map((h) => `${h.fromNodeId}->${h.toNodeId}`));
    return graph.edges.map((e) => {
      const used = traversed.has(`${e.source}->${e.target}`);
      const targetRunning = state.nodes[e.target]?.status === 'running';
      return {
        id: `${e.source}->${e.target}`,
        source: e.source,
        target: e.target,
        type: 'smoothstep',
        animated: used && targetRunning,
        style: used
          ? { stroke: 'hsl(var(--accent))', strokeWidth: 2 }
          : { stroke: 'hsl(var(--muted-foreground) / 0.45)', strokeDasharray: '4 4' },
      };
    });
  }, [graph, state.handoffs, state.nodes]);

  return (
    <ReactFlow<ExecNode, Edge>
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      colorMode={theme}
      fitView
      fitViewOptions={{ padding: 0.3, maxZoom: 1 }}
      nodesDraggable={false}
      nodesConnectable={false}
      edgesFocusable={false}
      onNodeClick={(_, node) => onSelect(node.id)}
      onPaneClick={() => onSelect(null)}
      minZoom={0.3}
      aria-label="Execution graph"
    >
      <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="hsl(var(--muted-foreground) / 0.3)" />
      <Controls position="bottom-left" showInteractive={false} />
      <Panel position="top-right">
        <div className="flex items-center gap-3 rounded-md border bg-card/95 px-2.5 py-1.5 text-[11px] text-muted-foreground shadow-card">
          <span className="flex items-center gap-1.5">
            <span className="h-0.5 w-5 rounded bg-accent" aria-hidden /> Handoff reported
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-0 w-5 border-t border-dashed border-muted-foreground" aria-hidden /> Planned path
          </span>
        </div>
      </Panel>
    </ReactFlow>
  );
}
