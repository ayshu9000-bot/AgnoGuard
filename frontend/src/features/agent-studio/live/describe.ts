import { RUN_STATUS_META } from '@/components/ui/status';
import type { ExecutionEvent } from './events';

export type EventTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';

export interface DescribedEvent {
  title: string;
  detail?: string;
  tone: EventTone;
  nodeId?: string;
}

const STATUS_TONE: Record<string, EventTone> = {
  completed: 'success',
  failed: 'danger',
  inconclusive: 'warning',
  awaiting_approval: 'warning',
  cancelled: 'neutral',
  running: 'info',
  planning: 'info',
  pending: 'neutral',
};

/** Human-readable timeline line for an event. Returns null for events shown only in Logs. */
export function describeEvent(event: ExecutionEvent, labelOf: (nodeId: string) => string): DescribedEvent | null {
  switch (event.type) {
    case 'execution.started':
      return { title: `Execution started for ${event.assessmentId}`, detail: `${event.graph.nodes.length} steps in plan`, tone: 'info' };
    case 'assessment.status':
      return {
        title: `Assessment ${RUN_STATUS_META[event.status].label.toLowerCase()}${event.verdict ? ` — verdict ${event.verdict.toUpperCase()}` : ''}`,
        detail: event.message,
        tone: STATUS_TONE[event.status] ?? 'neutral',
      };
    case 'node.status':
      return {
        title: `${labelOf(event.nodeId)}: ${RUN_STATUS_META[event.status].label.toLowerCase()}${event.attempt && event.attempt > 1 ? ` (attempt ${event.attempt})` : ''}`,
        detail: event.message,
        tone: STATUS_TONE[event.status] ?? 'neutral',
        nodeId: event.nodeId,
      };
    case 'handoff':
      return {
        title: `Handoff ${labelOf(event.fromNodeId)} → ${labelOf(event.toNodeId)}`,
        detail: event.summary,
        tone: 'neutral',
        nodeId: event.toNodeId,
      };
    case 'tool.started':
      return { title: `${labelOf(event.nodeId)} called ${event.toolName}`, tone: 'neutral', nodeId: event.nodeId };
    case 'tool.finished':
      return {
        title: `Tool call ${event.outcome === 'succeeded' ? 'succeeded' : 'failed'}`,
        detail: event.outcome === 'failed' ? event.error : event.output,
        tone: event.outcome === 'succeeded' ? 'success' : 'danger',
      };
    case 'finding.recorded':
      return {
        title: `${labelOf(event.nodeId)} recorded a ${event.severity} finding`,
        detail: event.title,
        tone: event.severity === 'critical' || event.severity === 'high' ? 'danger' : event.severity === 'medium' ? 'warning' : 'neutral',
        nodeId: event.nodeId,
      };
    case 'log':
      return null;
  }
}
