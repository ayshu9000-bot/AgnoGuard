import { useMemo } from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import { Tag } from 'antd';
import { Bot, CheckCircle2, Clock, GitBranch, Play, ShieldAlert, XCircle } from 'lucide-react';
import type { AutonomousPlan, PlannedTaskItem } from '@/types/autonomous';

interface TaskNodeData extends Record<string, unknown> {
  label: string;
  agentName?: string;
  organization?: string;
  tools?: string[];
  status: string;
  requiresApproval?: boolean;
}

export function formatAgentName(name?: string | null): string {
  if (!name) return 'Agent';
  let clean = name.replace(/\s*\([^)]*\)/g, '').trim();
  const lower = clean.toLowerCase();
  if (lower === 'qa-lead') clean = 'QA Lead Agent';
  else if (lower === 'security-lead') clean = 'Security Lead Agent';
  else if (lower === 'devops-lead') clean = 'DevOps Lead Agent';
  else if (lower === 'evidence-auditor' || lower === 'evidence auditor') clean = 'Evidence Auditor Agent';
  else if (lower === 'policy-engine' || lower === 'policy engine') clean = 'Policy Engine Agent';
  else if (lower === 'testing-agent' || lower === 'testing') clean = 'Testing Agent';
  else if (lower === 'orchestrator-agent' || lower === 'orchestrator') clean = 'Orchestrator Agent';
  else if (lower === 'discovery') clean = 'Discovery Agent';

  if (!clean.endsWith('Agent')) {
    clean = `${clean} Agent`;
  }
  return clean;
}

const STATUS_TAG_COLOR: Record<string, string> = {
  completed: 'success',
  running: 'processing',
  failed: 'error',
  blocked: 'warning',
  planned: 'default',
};

function TaskNode({ data }: NodeProps<Node<TaskNodeData, 'taskNode'>>) {
  const isWorking = data.status === 'running' || data.status === 'in_progress';
  const tagColor = STATUS_TAG_COLOR[data.status] ?? STATUS_TAG_COLOR.planned;
  const agentDisplayName = formatAgentName(data.agentName);

  return (
    <div
      className={`w-56 rounded-lg bg-card p-2.5 text-xs transition-all duration-300 ${
        isWorking ? 'animate-pulse' : ''
      }`}
      style={{
        // All agents components in the workflow share the exact same clean outline
        border: '1.5px solid #cbd5e1',
        borderColor: isWorking ? '#3b82f6' : '#cbd5e1',
        // When active/working, display a vibrant prominent glowing aura
        boxShadow: isWorking
          ? '0 0 0 3px rgba(59, 130, 246, 0.45), 0 0 25px 8px rgba(59, 130, 246, 0.65)'
          : '0 1px 3px 0 rgba(0, 0, 0, 0.06)',
      }}
    >
      <Handle type="target" position={Position.Left} className="!h-2.5 !w-2.5 !bg-primary" />
      <div className="flex items-start justify-between gap-1.5">
        <span className="font-semibold leading-snug text-foreground">{data.label}</span>
        <Tag color={tagColor} className="m-0 shrink-0 text-[10px]">
          {data.status}
        </Tag>
      </div>
      {agentDisplayName && (
        <div className="mt-1.5 flex items-center gap-1 text-[11px] text-muted-foreground">
          <Bot className={`h-3 w-3 shrink-0 ${isWorking ? 'text-blue-500 animate-bounce' : 'text-primary'}`} />
          <span className="truncate font-medium text-foreground">{agentDisplayName}</span>
          {data.organization && (
            <Tag className="ml-auto m-0 text-[10px]">{data.organization.toUpperCase()}</Tag>
          )}
        </div>
      )}
      {data.tools && data.tools.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {data.tools.slice(0, 3).map((t) => (
            <span key={t} className="rounded bg-muted px-1 py-0.5 font-mono text-[10px]">
              {t}
            </span>
          ))}
        </div>
      )}
      {data.requiresApproval && (
        <div className="mt-1.5 flex items-center gap-1 text-[10px] text-amber-600">
          <ShieldAlert className="h-3 w-3" /> Approval gated
        </div>
      )}
      <Handle type="source" position={Position.Right} className="!h-2.5 !w-2.5 !bg-primary" />
    </div>
  );
}

function EndpointNode({ data }: NodeProps<Node<{ label: string; kind: 'start' | 'end'; status: string }, 'endpointNode'>>) {
  const Icon =
    data.kind === 'start'
      ? Play
      : data.status === 'completed'
        ? CheckCircle2
        : data.status === 'failed'
          ? XCircle
          : data.status === 'paused'
            ? Clock
            : GitBranch;

  return (
    <div className="flex items-center gap-2 rounded-full border bg-card px-3.5 py-2 text-xs font-semibold shadow-sm">
      {data.kind === 'end' && <Handle type="target" position={Position.Left} className="!h-2.5 !w-2.5 !bg-primary" />}
      <Icon className="h-3.5 w-3.5 text-primary" />
      <span>{data.label}</span>
      {data.kind === 'start' && <Handle type="source" position={Position.Right} className="!h-2.5 !w-2.5 !bg-primary" />}
    </div>
  );
}

const nodeTypes = {
  taskNode: TaskNode,
  endpointNode: EndpointNode,
};

export function WorkflowArchitectureGraph({
  plan,
  overallStatus,
}: {
  plan?: AutonomousPlan;
  overallStatus: string;
}) {
  const { nodes, edges } = useMemo(() => {
    const tasks: PlannedTaskItem[] = plan?.tasks ?? [];
    const groups = new Map<number, PlannedTaskItem[]>();
    for (const t of tasks) {
      const g = t.parallelGroup ?? 1;
      const list = groups.get(g) ?? [];
      list.push(t);
      groups.set(g, list);
    }

    const sortedGroups = Array.from(groups.keys()).sort((a, b) => a - b);
    const builtNodes: Node[] = [
      {
        id: 'start',
        type: 'endpointNode',
        position: { x: 20, y: 120 },
        data: { label: 'Intake & Discovery', kind: 'start', status: overallStatus },
      },
    ];

    const builtEdges: Edge[] = [];
    const colWidth = 280;
    const rowHeight = 135;

    sortedGroups.forEach((groupNum, colIdx) => {
      const groupTasks = groups.get(groupNum) ?? [];
      const startY = Math.max(20, 120 - ((groupTasks.length - 1) * rowHeight) / 2);

      groupTasks.forEach((t, rowIdx) => {
        builtNodes.push({
          id: t.taskId,
          type: 'taskNode',
          position: { x: 240 + colIdx * colWidth, y: startY + rowIdx * rowHeight },
          data: {
            label: t.title,
            agentName: t.agentName,
            organization: t.organization,
            tools: t.tools,
            status: overallStatus === 'running' && t.status === 'planned' ? 'planned' : t.status,
            requiresApproval: t.requiresApproval,
          },
        });

        if (!t.dependsOn || t.dependsOn.length === 0) {
          builtEdges.push({
            id: `e-start-${t.taskId}`,
            source: 'start',
            target: t.taskId,
            animated: overallStatus === 'running',
            markerEnd: { type: MarkerType.ArrowClosed },
          });
        } else {
          for (const dep of t.dependsOn) {
            builtEdges.push({
              id: `e-${dep}-${t.taskId}`,
              source: dep,
              target: t.taskId,
              animated: overallStatus === 'running',
              markerEnd: { type: MarkerType.ArrowClosed },
            });
          }
        }
      });
    });

    const endX = 240 + sortedGroups.length * colWidth;
    builtNodes.push({
      id: 'end',
      type: 'endpointNode',
      position: { x: endX, y: 120 },
      data: { label: 'Release Passport', kind: 'end', status: overallStatus },
    });

    // Connect last group's tasks to Release Passport
    const lastGroup = sortedGroups[sortedGroups.length - 1];
    for (const t of groups.get(lastGroup) ?? []) {
      builtEdges.push({
        id: `e-${t.taskId}-end`,
        source: t.taskId,
        target: 'end',
        animated: overallStatus === 'running',
        markerEnd: { type: MarkerType.ArrowClosed },
      });
    }

    return { nodes: builtNodes, edges: builtEdges };
  }, [plan, overallStatus]);

  return (
    <div className="h-[370px] w-full rounded-lg border bg-muted/10">
      <ReactFlowProvider>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          proOptions={{ hideAttribution: true }}
          nodesDraggable={false}
          nodesConnectable={false}
        >
          <Background variant={BackgroundVariant.Dots} gap={16} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}
