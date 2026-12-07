import { z } from 'zod';
import { AGENT_ROLES, CONDITION_OPERATORS, type WorkflowDefinition } from './types';

/*
 * Structural schema for workflow definitions loaded from storage, the backend or
 * any other untrusted source. Parsing guarantees shape and size limits; semantic
 * rules (permissions, graph structure) are enforced by validateWorkflow().
 */

const id = z.string().min(1).max(100);
const text = (max: number) => z.string().max(max);
const num = z.number().finite();

const nodeBase = {
  templateId: text(80),
  label: text(120),
  description: text(1000),
};

const agentConfig = z
  .object({
    role: z.enum(AGENT_ROLES),
    responsibility: text(2000),
    model: z.object({ modelId: text(80), temperature: num, maxOutputTokens: num }).strict(),
    tools: z.array(text(80)).max(50),
    permissions: z.array(text(80)).max(50),
    inputSchema: text(20_000),
    outputSchema: text(20_000),
    timeoutSeconds: num,
    maxRetries: num,
    maxToolCalls: num,
  })
  .strict();

const nodeData = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('agent'), ...nodeBase, config: agentConfig }).strict(),
  z
    .object({
      kind: z.literal('tool'),
      ...nodeBase,
      config: z.object({ toolId: text(80), requiresApproval: z.boolean() }).strict(),
    })
    .strict(),
  z
    .object({
      kind: z.literal('mcp'),
      ...nodeBase,
      config: z
        .object({
          serverId: text(64),
          transport: z.enum(['http', 'stdio']),
          allowedCapabilities: z.array(text(80)).max(50),
        })
        .strict(),
    })
    .strict(),
  z
    .object({
      kind: z.literal('condition'),
      ...nodeBase,
      config: z.object({ field: text(120), operator: z.enum(CONDITION_OPERATORS), value: text(200) }).strict(),
    })
    .strict(),
  z
    .object({
      kind: z.literal('approval'),
      ...nodeBase,
      config: z.object({ approverRole: text(60), instructions: text(1000), expiresAfterHours: num }).strict(),
    })
    .strict(),
  z
    .object({
      kind: z.literal('evidence'),
      ...nodeBase,
      config: z.object({ requiredArtifacts: z.array(text(60)).max(30), retentionDays: num }).strict(),
    })
    .strict(),
  z
    .object({
      kind: z.literal('policy'),
      ...nodeBase,
      config: z
        .object({
          policyId: text(80),
          failOnMissingEvidence: z.literal(true),
          treatToolFailureAs: z.enum(['fail', 'inconclusive']),
        })
        .strict(),
    })
    .strict(),
]);

export const workflowDefinitionSchema = z
  .object({
    schemaVersion: z.literal(1),
    id,
    name: text(120),
    version: text(40),
    updatedAt: text(40),
    nodes: z.array(z.object({ id, position: z.object({ x: num, y: num }), data: nodeData }).strict()).max(200),
    edges: z.array(z.object({ id, source: id, target: id }).strict()).max(500),
  })
  .strict();

export type ParseResult = { ok: true; definition: WorkflowDefinition } | { ok: false; error: string };

export function parseWorkflowDefinition(input: unknown): ParseResult {
  const result = workflowDefinitionSchema.safeParse(input);
  if (!result.success) {
    const first = result.error.issues[0];
    const path = first?.path.join('.') || 'definition';
    return { ok: false, error: first ? `${path}: ${first.message}` : 'Invalid workflow definition.' };
  }
  return { ok: true, definition: result.data as WorkflowDefinition };
}
