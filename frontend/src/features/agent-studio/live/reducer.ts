import { TERMINAL_RUN_STATUSES, type RunStatus, type Verdict } from '@/types/domain';
import type { ExecutionEvent, ExecutionGraph, FindingEvent } from './events';

/*
 * Execution state is derived ONLY from backend events. Nothing here is guessed:
 * a node is "running" only after the orchestrator says so, a handoff exists only
 * when a handoff event arrives, and durations come from reported timestamps.
 */

export interface NodeRuntime {
  status: RunStatus;
  startedAt: string | null;
  finishedAt: string | null;
  lastMessage: string | null;
  attempts: number;
  tokens: { input: number; output: number } | null;
  errors: string[];
}

export interface ToolCall {
  callId: string;
  nodeId: string;
  toolName: string;
  startedAt: string;
  finishedAt: string | null;
  outcome: 'running' | 'succeeded' | 'failed';
  input?: string;
  output?: string;
  error?: string;
}

export interface Handoff {
  id: string;
  ts: string;
  fromNodeId: string;
  toNodeId: string;
  summary?: string;
}

export interface ExecutionState {
  assessmentId: string | null;
  status: RunStatus | null;
  verdict: Verdict | null;
  statusMessage: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  graph: ExecutionGraph | null;
  nodes: Record<string, NodeRuntime>;
  toolCalls: Record<string, ToolCall>;
  toolCallOrder: string[];
  handoffs: Handoff[];
  findings: FindingEvent[];
  events: ExecutionEvent[];
  rejectedEvents: number;
}

export type ExecutionAction = { type: 'event'; event: ExecutionEvent } | { type: 'rejected' } | { type: 'reset' };

export const MAX_EVENTS = 2000;

export const initialExecutionState: ExecutionState = {
  assessmentId: null,
  status: null,
  verdict: null,
  statusMessage: null,
  startedAt: null,
  finishedAt: null,
  graph: null,
  nodes: {},
  toolCalls: {},
  toolCallOrder: [],
  handoffs: [],
  findings: [],
  events: [],
  rejectedEvents: 0,
};

const emptyRuntime = (): NodeRuntime => ({
  status: 'pending',
  startedAt: null,
  finishedAt: null,
  lastMessage: null,
  attempts: 0,
  tokens: null,
  errors: [],
});

const ACTIVE_NODE_STATES = new Set<RunStatus>(['planning', 'running', 'awaiting_approval']);

export function executionReducer(state: ExecutionState, action: ExecutionAction): ExecutionState {
  if (action.type === 'reset') return initialExecutionState;
  if (action.type === 'rejected') return { ...state, rejectedEvents: state.rejectedEvents + 1 };

  const event = action.event;
  const events = state.events.length >= MAX_EVENTS ? [...state.events.slice(1), event] : [...state.events, event];

  switch (event.type) {
    case 'execution.started':
      return {
        ...initialExecutionState,
        rejectedEvents: state.rejectedEvents,
        assessmentId: event.assessmentId,
        status: 'pending',
        startedAt: event.ts,
        graph: event.graph,
        nodes: Object.fromEntries(event.graph.nodes.map((n) => [n.id, emptyRuntime()])),
        events: [event],
      };

    case 'assessment.status':
      return {
        ...state,
        events,
        status: event.status,
        verdict: event.verdict !== undefined ? event.verdict : state.verdict,
        statusMessage: event.message ?? state.statusMessage,
        finishedAt: TERMINAL_RUN_STATUSES.has(event.status) ? event.ts : state.finishedAt,
      };

    case 'node.status': {
      const prev = state.nodes[event.nodeId] ?? emptyRuntime();
      const becomingActive = ACTIVE_NODE_STATES.has(event.status);
      const next: NodeRuntime = {
        ...prev,
        status: event.status,
        startedAt: prev.startedAt ?? (becomingActive ? event.ts : null),
        finishedAt: TERMINAL_RUN_STATUSES.has(event.status) ? event.ts : becomingActive ? null : prev.finishedAt,
        lastMessage: event.message ?? prev.lastMessage,
        attempts: event.attempt ?? (becomingActive ? Math.max(prev.attempts, 1) : prev.attempts),
        tokens: event.tokens ?? prev.tokens,
        errors: event.status === 'failed' && event.message ? [...prev.errors, event.message] : prev.errors,
      };
      return { ...state, events, nodes: { ...state.nodes, [event.nodeId]: next } };
    }

    case 'handoff':
      return {
        ...state,
        events,
        handoffs: [...state.handoffs, { id: event.id, ts: event.ts, fromNodeId: event.fromNodeId, toNodeId: event.toNodeId, summary: event.summary }],
      };

    case 'tool.started':
      return {
        ...state,
        events,
        toolCalls: {
          ...state.toolCalls,
          [event.callId]: {
            callId: event.callId,
            nodeId: event.nodeId,
            toolName: event.toolName,
            startedAt: event.ts,
            finishedAt: null,
            outcome: 'running',
            input: event.input,
          },
        },
        toolCallOrder: state.toolCalls[event.callId] ? state.toolCallOrder : [...state.toolCallOrder, event.callId],
      };

    case 'tool.finished': {
      const call = state.toolCalls[event.callId];
      if (!call) return { ...state, events };
      const nodes =
        event.outcome === 'failed' && event.error && state.nodes[call.nodeId]
          ? {
              ...state.nodes,
              [call.nodeId]: { ...state.nodes[call.nodeId], errors: [...state.nodes[call.nodeId].errors, `${call.toolName}: ${event.error}`] },
            }
          : state.nodes;
      return {
        ...state,
        events,
        nodes,
        toolCalls: {
          ...state.toolCalls,
          [event.callId]: { ...call, finishedAt: event.ts, outcome: event.outcome, output: event.output, error: event.error },
        },
      };
    }

    case 'finding.recorded':
      return state.findings.some((f) => f.findingId === event.findingId)
        ? { ...state, events }
        : { ...state, events, findings: [...state.findings, event] };

    case 'log':
      return { ...state, events };
  }
}
