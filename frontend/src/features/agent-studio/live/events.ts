import { z } from 'zod';
import { RUN_STATUSES } from '@/types/domain';
import { AGENT_ROLES, NODE_KINDS } from '../workflow/types';

/*
 * PROPOSED execution event contract (Server-Sent Events, one JSON object per
 * `data:` line). Events come from the AgnoGuard orchestrator; the UI only renders
 * them and never infers activity that was not reported. Every event is validated
 * before use — malformed events are counted and dropped.
 */

const id = z.string().min(1).max(120);
const timestamp = z
  .string()
  .max(40)
  .refine((v) => !Number.isNaN(Date.parse(v)), 'Invalid timestamp');
const base = { id, ts: timestamp };
const runStatus = z.enum(RUN_STATUSES);

export const executionEventSchema = z.discriminatedUnion('type', [
  z.object({
    type: z.literal('execution.started'),
    ...base,
    assessmentId: id,
    graph: z.object({
      nodes: z
        .array(
          z.object({
            id,
            label: z.string().max(120),
            kind: z.enum(NODE_KINDS),
            role: z.enum(AGENT_ROLES).optional(),
            /** Configuration the orchestrator actually applied to this step. */
            details: z
              .object({
                objective: z.string().max(2000).optional(),
                productName: z.string().max(200).optional(),
                modelId: z.string().max(80).optional(),
                temperature: z.number().finite().optional(),
                maxOutputTokens: z.number().int().positive().optional(),
                tools: z.array(z.string().max(80)).max(50).optional(),
                mcpServers: z.array(z.string().max(80)).max(50).optional(),
              })
              .optional(),
          }),
        )
        .max(200),
      edges: z.array(z.object({ source: id, target: id })).max(500),
    }),
  }),
  z.object({
    type: z.literal('assessment.status'),
    ...base,
    status: runStatus,
    verdict: z.enum(['pass', 'fail', 'inconclusive']).nullable().optional(),
    message: z.string().max(2000).optional(),
  }),
  z.object({
    type: z.literal('node.status'),
    ...base,
    nodeId: id,
    status: runStatus,
    message: z.string().max(2000).optional(),
    attempt: z.number().int().min(1).max(100).optional(),
    tokens: z.object({ input: z.number().int().nonnegative(), output: z.number().int().nonnegative() }).optional(),
  }),
  z.object({
    type: z.literal('handoff'),
    ...base,
    fromNodeId: id,
    toNodeId: id,
    summary: z.string().max(2000).optional(),
  }),
  z.object({
    type: z.literal('tool.started'),
    ...base,
    nodeId: id,
    callId: id,
    toolName: z.string().max(120),
    input: z.string().max(10_000).optional(),
  }),
  z.object({
    type: z.literal('tool.finished'),
    ...base,
    callId: id,
    outcome: z.enum(['succeeded', 'failed']),
    output: z.string().max(10_000).optional(),
    error: z.string().max(2000).optional(),
  }),
  z.object({
    type: z.literal('finding.recorded'),
    ...base,
    nodeId: id,
    findingId: id,
    severity: z.enum(['critical', 'high', 'medium', 'low', 'info']),
    title: z.string().max(500),
    callId: id.optional(),
  }),
  z.object({
    type: z.literal('log'),
    ...base,
    level: z.enum(['debug', 'info', 'warn', 'error']),
    nodeId: id.optional(),
    message: z.string().max(10_000),
  }),
]);

export type ExecutionEvent = z.infer<typeof executionEventSchema>;
export type ExecutionGraph = Extract<ExecutionEvent, { type: 'execution.started' }>['graph'];
export type GraphNodeRef = ExecutionGraph['nodes'][number];
export type LogLevel = Extract<ExecutionEvent, { type: 'log' }>['level'];
export type FindingEvent = Extract<ExecutionEvent, { type: 'finding.recorded' }>;
