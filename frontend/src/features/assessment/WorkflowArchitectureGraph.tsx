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
import { Bot, CheckCircle2, CircleDashed, Clock, GitBranch, Loader2, Play, ShieldAlert, XCircle, type LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useTheme } from '@/state/theme';
import type { AutonomousPlan, PlannedTaskItem } from '@/types/autonomous';

interface TaskNodeData extends Record<string, unknown> {
  label: string;
  agentName?: string;
  organization?: string;
  tools?: string[];
  status: string;
  requiresApproval?: boolean;
  isSelected?: boolean;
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

type Tone = 'done' | 'failed' | 'active' | 'blocked' | 'planned';

function toneOf(status: string): Tone {
  const s = status.toLowerCase();
  if (s === 'completed' || s === 'done' || s === 'passed') return 'done';
  if (s === 'failed' || s === 'error') return 'failed';
  if (s === 'running' || s === 'in_progress') return 'active';
  if (s === 'blocked' || s === 'paused' || s === 'awaiting_approval') return 'blocked';
  return 'planned';
}

/** Theme tokens only (no fixed hex colours), so nodes read well in light and dark mode. */
const TONE: Record<Tone, { card: string; chip: string; icon: LucideIcon; iconClass: string; label: string; stroke: string | null }> = {
  done: { card: 'border-success/70 bg-success/[0.05]', chip: 'bg-success/15 text-success', icon: CheckCircle2, iconClass: 'text-success', label: 'Completed', stroke: 'hsl(var(--success))' },
  failed: { card: 'border-danger/80 bg-danger/[0.06]', chip: 'bg-danger/15 text-danger', icon: XCircle, iconClass: 'text-danger', label: 'Failed', stroke: 'hsl(var(--danger))' },
  active: { card: 'border-primary shadow-[0_0_0_4px_hsl(var(--primary)/0.2)]', chip: 'bg-primary/15 text-primary', icon: Loader2, iconClass: 'animate-spin text-primary', label: 'Running', stroke: null },
  blocked: { card: 'border-warning shadow-[0_0_0_4px_hsl(var(--warning)/0.18)]', chip: 'bg-warning/15 text-warning', icon: Clock, iconClass: 'text-warning', label: 'Blocked', stroke: null },
  planned: { card: 'border-dashed border-border', chip: 'bg-muted text-muted-foreground', icon: CircleDashed, iconClass: 'text-muted-foreground', label: 'Planned', stroke: null },
};

const HANDLE = '!h-3 !w-3 !border-2 !border-card !bg-muted-foreground';

function TaskNode({ data }: NodeProps<Node<TaskNodeData, 'taskNode'>>) {
  const tone = TONE[toneOf(data.status)];
  const StatusIcon = tone.icon;
  const agentDisplayName = formatAgentName(data.agentName);

  return (
    <div
      className={cn(
        'relative w-[260px] cursor-pointer rounded-xl border-[1.5px] bg-card p-3 text-xs text-foreground shadow-card transition-[box-shadow,border-color,background-color] duration-300 hover:shadow-pop',
        tone.card,
        data.isSelected && '!border-primary ring-2 ring-primary/40',
      )}
    >
      <Handle type="target" position={Position.Left} className={HANDLE} />
      <div className="flex items-start gap-2">
        <span className="min-w-0 flex-1 text-[13px] font-semibold leading-snug">{data.label}</span>
        <StatusIcon className={cn('mt-0.5 h-4 w-4 shrink-0', tone.iconClass)} aria-hidden />
      </div>
      <div className="mt-2 flex items-center gap-1.5 text-[11px]">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
          <Bot className="h-3.5 w-3.5" aria-hidden />
        </span>
        <span className="min-w-0 truncate font-medium">{agentDisplayName}</span>
        {data.organization && (
          <span className="ml-auto shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-muted-foreground">
            {data.organization.toUpperCase()}
          </span>
        )}
      </div>
      {data.tools && data.tools.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {data.tools.slice(0, 3).map((t) => (
            <span key={t} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
              {t}
            </span>
          ))}
          {data.tools.length > 3 && <span className="px-1 py-0.5 text-[10px] text-muted-foreground">+{data.tools.length - 3}</span>}
        </div>
      )}
      <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border/70 pt-2">
        <span className={cn('rounded-md px-1.5 py-0.5 text-[11px] font-semibold', tone.chip)}>{tone.label}</span>
        {data.requiresApproval && (
          <span className="flex items-center gap-1 text-[11px] font-medium text-warning">
            <ShieldAlert className="h-3.5 w-3.5" aria-hidden /> Approval
          </span>
        )}
      </div>
      <Handle type="source" position={Position.Right} className={HANDLE} />
    </div>
  );
}

function EndpointNode({ data }: NodeProps<Node<{ label: string; kind: 'start' | 'end'; status: string; isSelected?: boolean }, 'endpointNode'>>) {
  const tone = data.kind === 'end' ? toneOf(data.status) : 'planned';
  const Icon = data.kind === 'start' ? Play : tone === 'done' ? CheckCircle2 : tone === 'failed' ? XCircle : tone === 'blocked' ? Clock : GitBranch;

  return (
    <div
      className={cn(
        'flex cursor-pointer items-center gap-2 rounded-full border-[1.5px] bg-card px-4 py-2.5 text-[13px] font-semibold text-foreground shadow-card transition-all hover:shadow-pop',
        data.kind === 'end' && tone === 'done' && 'border-success/70 bg-success/[0.06]',
        data.kind === 'end' && tone === 'failed' && 'border-danger/80 bg-danger/[0.06]',
        data.kind === 'start' && 'border-primary/60',
        data.isSelected && '!border-primary ring-2 ring-primary/40',
      )}
    >
      {data.kind === 'end' && <Handle type="target" position={Position.Left} className={HANDLE} />}
      <span
        className={cn(
          'flex h-7 w-7 items-center justify-center rounded-full',
          data.kind === 'end' && tone === 'done' ? 'bg-success/15 text-success' : data.kind === 'end' && tone === 'failed' ? 'bg-danger/15 text-danger' : 'bg-primary/10 text-primary',
        )}
      >
        <Icon className="h-4 w-4" aria-hidden />
      </span>
      <span>{data.label}</span>
      {data.kind === 'start' && <Handle type="source" position={Position.Right} className={HANDLE} />}
    </div>
  );
}

/** An edge drawn from a task's own result: solid in its colour once it finished, dashed before. */
function edgeStyle(sourceStatus: string, running: boolean): Pick<Edge, 'animated' | 'style' | 'markerEnd'> {
  const stroke = TONE[toneOf(sourceStatus)].stroke;
  const color = stroke ?? 'hsl(var(--muted-foreground) / 0.55)';
  return {
    animated: running,
    markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
    style: stroke ? { stroke, strokeWidth: 2.25 } : { stroke: color, strokeWidth: 1.5, strokeDasharray: '6 5' },
  };
}

const nodeTypes = {
  taskNode: TaskNode,
  endpointNode: EndpointNode,
};

export function WorkflowArchitectureGraph({
  plan,
  overallStatus,
  selectedNodeId,
  onSelectNode,
}: {
  plan?: AutonomousPlan;
  overallStatus: string;
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string) => void;
}) {
  const { theme } = useTheme();
  const { nodes, edges } = useMemo(() => {
    const tasks: PlannedTaskItem[] = plan?.tasks ?? [];
    const statusOf = new Map(tasks.map((t) => [t.taskId, overallStatus === 'running' && t.status === 'planned' ? 'planned' : t.status]));
    const groups = new Map<number, PlannedTaskItem[]>();
    for (const t of tasks) {
      const g = t.parallelGroup ?? 1;
      const list = groups.get(g) ?? [];
      list.push(t);
      groups.set(g, list);
    }

    const sortedGroups = Array.from(groups.keys()).sort((a, b) => a - b);
    // Room for a full task card (about 150px tall, 260px wide) so parallel tasks never overlap.
    const colWidth = 300;
    const rowHeight = 190;
    const centerY = 0;
    const builtNodes: Node[] = [
      {
        id: 'start',
        type: 'endpointNode',
        position: { x: 0, y: centerY + 55 },
        data: { label: 'Intake & Discovery', kind: 'start', status: overallStatus, isSelected: selectedNodeId === 'start' },
      },
    ];

    const builtEdges: Edge[] = [];
    const running = overallStatus === 'running';
    const firstCol = 230;

    sortedGroups.forEach((groupNum, colIdx) => {
      const groupTasks = groups.get(groupNum) ?? [];
      const startY = centerY - ((groupTasks.length - 1) * rowHeight) / 2;

      groupTasks.forEach((t, rowIdx) => {
        builtNodes.push({
          id: t.taskId,
          type: 'taskNode',
          position: { x: firstCol + colIdx * colWidth, y: startY + rowIdx * rowHeight },
          data: {
            label: t.title,
            agentName: t.agentName,
            organization: t.organization,
            tools: t.tools,
            status: statusOf.get(t.taskId) ?? t.status,
            requiresApproval: t.requiresApproval,
            isSelected: selectedNodeId === t.taskId,
          },
        });

        const targetRunning = toneOf(statusOf.get(t.taskId) ?? '') === 'active';
        if (!t.dependsOn || t.dependsOn.length === 0) {
          // Intake has finished once any task exists past it.
          builtEdges.push({
            id: `e-start-${t.taskId}`,
            source: 'start',
            target: t.taskId,
            ...edgeStyle(toneOf(statusOf.get(t.taskId) ?? '') === 'planned' ? 'planned' : 'completed', running && targetRunning),
          });
        } else {
          for (const dep of t.dependsOn) {
            builtEdges.push({
              id: `e-${dep}-${t.taskId}`,
              source: dep,
              target: t.taskId,
              ...edgeStyle(statusOf.get(dep) ?? 'planned', running && targetRunning),
            });
          }
        }
      });
    });

    const endX = firstCol + sortedGroups.length * colWidth;
    builtNodes.push({
      id: 'end',
      type: 'endpointNode',
      position: { x: endX, y: centerY + 55 },
      data: { label: 'Release Passport', kind: 'end', status: overallStatus, isSelected: selectedNodeId === 'end' },
    });

    // Connect last group's tasks to Release Passport
    const lastGroup = sortedGroups[sortedGroups.length - 1];
    for (const t of groups.get(lastGroup) ?? []) {
      builtEdges.push({
        id: `e-${t.taskId}-end`,
        source: t.taskId,
        target: 'end',
        ...edgeStyle(statusOf.get(t.taskId) ?? 'planned', false),
      });
    }

    return { nodes: builtNodes, edges: builtEdges };
  }, [plan, overallStatus, selectedNodeId]);

  return (
    <div className="h-[420px] w-full overflow-hidden rounded-xl border bg-muted/20">
      <ReactFlowProvider>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          colorMode={theme}
          fitView
          fitViewOptions={{ padding: 0.06, maxZoom: 1 }}
          minZoom={0.3}
          proOptions={{ hideAttribution: true }}
          nodesDraggable={false}
          nodesConnectable={false}
          onNodeClick={(_event, node) => onSelectNode?.(node.id)}
        >
          <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="hsl(var(--muted-foreground) / 0.3)" />
          <Controls showInteractive={false} position="bottom-left" />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}
