import {
  APPROVER_ROLES,
  EVIDENCE_ARTIFACTS,
  MODEL_OPTIONS,
  POLICIES,
  ROLE_META,
  ROLE_PERMISSIONS,
  getPermission,
  getTool,
} from './catalog';
import { CONNECTION_RULES, KIND_LABELS, hasOutput } from './rules';
import { CONDITION_OPERATORS, type AgentConfig, type AgnoNodeData } from './types';

export type IssueSeverity = 'error' | 'warning';

export interface ValidationIssue {
  id: string;
  severity: IssueSeverity;
  message: string;
  nodeId?: string;
}

export interface WorkflowInput {
  name: string;
  version: string;
  nodes: ReadonlyArray<{ id: string; data: AgnoNodeData }>;
  edges: ReadonlyArray<{ id: string; source: string; target: string }>;
}

const SEMVER = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;
const WORKFLOW_NAME = /^[\p{L}\p{N} _.()-]+$/u;
const IDENTIFIER = /^[a-z0-9][a-z0-9._-]{1,62}$/i;
const CAPABILITY = /^[a-z0-9][a-z0-9._:-]{0,79}$/i;
const FIELD_PATH = /^[a-zA-Z_][\w]*(\.[a-zA-Z_][\w]*)*$/;

const isIntInRange = (value: number, min: number, max: number) => Number.isInteger(value) && value >= min && value <= max;
const isInRange = (value: number, min: number, max: number) => Number.isFinite(value) && value >= min && value <= max;

/** Returns an error message, or null when the text is a JSON Schema object with `"type": "object"`. */
export function checkJsonSchema(text: string): string | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return 'is not valid JSON.';
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return 'must be a JSON object.';
  if ((parsed as { type?: unknown }).type !== 'object') return 'must declare "type": "object".';
  return null;
}

/**
 * Validates a workflow definition. Runs on every edit and again before saving.
 * Definitions are treated as untrusted (they may be imported or AI-generated),
 * so every structural rule enforced by the canvas is re-checked here.
 */
export function validateWorkflow(input: WorkflowInput): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  const add = (severity: IssueSeverity, message: string, nodeId?: string) =>
    issues.push({ id: `issue-${issues.length}`, severity, message, nodeId });

  // ── Metadata ──
  const name = input.name.trim();
  if (!name) add('error', 'Workflow name is required.');
  else if (name.length > 80) add('error', 'Workflow name must be 80 characters or fewer.');
  else if (!WORKFLOW_NAME.test(name)) add('error', 'Workflow name may only contain letters, numbers, spaces and . _ - ( ).');
  if (!SEMVER.test(input.version.trim())) add('error', 'Version must use semantic versioning, for example 1.0.0.');

  const { nodes, edges } = input;
  if (nodes.length === 0) {
    add('error', 'The workflow is empty. Drag components from the library to begin.');
    return issues;
  }

  // ── Graph structure ──
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const incoming = new Map<string, string[]>(nodes.map((n) => [n.id, []]));
  const outgoing = new Map<string, string[]>(nodes.map((n) => [n.id, []]));

  for (const edge of edges) {
    const source = byId.get(edge.source);
    const target = byId.get(edge.target);
    if (!source || !target) {
      add('error', 'A connection references a node that no longer exists.');
      continue;
    }
    if (source.id === target.id || !CONNECTION_RULES[source.data.kind].includes(target.data.kind)) {
      add('error', `${KIND_LABELS[source.data.kind]} → ${KIND_LABELS[target.data.kind]} is not an allowed connection.`, source.id);
      continue;
    }
    outgoing.get(source.id)?.push(target.id);
    incoming.get(target.id)?.push(source.id);
  }

  if (hasCycle(nodes.map((n) => n.id), outgoing)) {
    add('error', 'The workflow contains a loop. Assessments must flow in one direction.');
  }

  const kinds = new Set(nodes.map((n) => n.data.kind));
  if (!kinds.has('agent')) add('error', 'Add at least one agent.');
  if (!kinds.has('evidence')) add('error', 'Add an Evidence collection node so results are recorded as evidence.');
  if (!kinds.has('policy')) add('error', 'End the workflow with a Policy engine node so every run produces a verdict.');

  const ancestorCache = new Map<string, Set<string>>();
  const ancestorsOf = (id: string): Set<string> => {
    const cached = ancestorCache.get(id);
    if (cached) return cached;
    const seen = new Set<string>();
    const stack = [...(incoming.get(id) ?? [])];
    while (stack.length) {
      const current = stack.pop() as string;
      if (seen.has(current)) continue;
      seen.add(current);
      stack.push(...(incoming.get(current) ?? []));
    }
    ancestorCache.set(id, seen);
    return seen;
  };
  const hasUpstreamApproval = (id: string) => [...ancestorsOf(id)].some((a) => byId.get(a)?.data.kind === 'approval');
  const reachesPolicy = (id: string) => {
    const seen = new Set<string>();
    const stack = [...(outgoing.get(id) ?? [])];
    while (stack.length) {
      const current = stack.pop() as string;
      if (seen.has(current)) continue;
      seen.add(current);
      if (byId.get(current)?.data.kind === 'policy') return true;
      stack.push(...(outgoing.get(current) ?? []));
    }
    return false;
  };

  // ── Per-node rules ──
  for (const node of nodes) {
    const { data } = node;
    const ins = incoming.get(node.id) ?? [];
    const outs = outgoing.get(node.id) ?? [];
    const label = data.label.trim() || KIND_LABELS[data.kind];
    const q = `“${label}”`;

    if (!data.label.trim()) add('error', `${KIND_LABELS[data.kind]} node needs a name.`, node.id);

    if (ins.length === 0) {
      if (data.kind !== 'agent') add('error', `${q} has no incoming connection, so it would never run.`, node.id);
      else if (data.config.role !== 'planning')
        add('warning', `${q} starts the workflow. Workflows normally start with a Planning Agent.`, node.id);
    }

    if (hasOutput(data.kind) && data.kind !== 'evidence') {
      if (outs.length === 0) add('warning', `${q} has no outgoing connection; its results are not used downstream.`, node.id);
      else if (data.kind === 'agent' && !reachesPolicy(node.id))
        add('warning', `${q} does not lead to a Policy engine, so its results cannot affect the verdict.`, node.id);
    }

    switch (data.kind) {
      case 'agent':
        validateAgent(node.id, q, data.config, hasUpstreamApproval(node.id), add);
        break;

      case 'tool': {
        const tool = getTool(data.config.toolId);
        if (!tool) {
          add('error', `${q}: select a registered tool.`, node.id);
          break;
        }
        for (const parentId of ins) {
          const parent = byId.get(parentId);
          if (parent?.data.kind === 'agent' && !tool.roles.includes(parent.data.config.role)) {
            add('error', `${q} cannot be invoked by ${ROLE_META[parent.data.config.role].label}s.`, node.id);
          }
        }
        if (data.config.requiresApproval && !hasUpstreamApproval(node.id)) {
          add('error', `${q} requires approval, but no Approval gate precedes it.`, node.id);
        }
        break;
      }

      case 'mcp': {
        if (!IDENTIFIER.test(data.config.serverId)) add('error', `${q}: enter the identifier of a registered MCP server.`, node.id);
        if (data.config.allowedCapabilities.length === 0)
          add('error', `${q}: allow at least one capability. Nothing is granted by default.`, node.id);
        const bad = data.config.allowedCapabilities.find((c) => !CAPABILITY.test(c));
        if (bad) add('error', `${q}: “${bad}” is not a valid capability name.`, node.id);
        break;
      }

      case 'condition':
        if (!FIELD_PATH.test(data.config.field)) add('error', `${q}: field must be a dotted path such as findings.critical.`, node.id);
        if (!CONDITION_OPERATORS.includes(data.config.operator)) add('error', `${q}: choose a comparison operator.`, node.id);
        if (!data.config.value.trim()) add('error', `${q}: enter a value to compare against.`, node.id);
        break;

      case 'approval':
        if (!APPROVER_ROLES.some((r) => r.id === data.config.approverRole)) add('error', `${q}: choose an approver role.`, node.id);
        if (!isIntInRange(data.config.expiresAfterHours, 1, 168)) add('error', `${q}: expiry must be 1–168 hours.`, node.id);
        break;

      case 'evidence':
        if (data.config.requiredArtifacts.length === 0) add('error', `${q}: require at least one artifact.`, node.id);
        if (data.config.requiredArtifacts.some((a) => !EVIDENCE_ARTIFACTS.some((e) => e.id === a)))
          add('error', `${q}: contains an unknown artifact type.`, node.id);
        if (!isIntInRange(data.config.retentionDays, 1, 3650)) add('error', `${q}: retention must be 1–3650 days.`, node.id);
        if (!outs.some((id) => byId.get(id)?.data.kind === 'policy'))
          add('error', `${q} must connect to a Policy engine.`, node.id);
        break;

      case 'policy':
        if (!POLICIES.some((p) => p.id === data.config.policyId)) add('error', `${q}: choose a policy.`, node.id);
        if (data.config.failOnMissingEvidence !== true)
          add('error', `${q}: missing evidence must always prevent a PASS verdict.`, node.id);
        if (data.config.treatToolFailureAs !== 'fail' && data.config.treatToolFailureAs !== 'inconclusive')
          add('error', `${q}: a failed tool must result in FAIL or INCONCLUSIVE.`, node.id);
        break;
    }
  }

  return issues;
}

function validateAgent(
  id: string,
  q: string,
  config: AgentConfig,
  hasUpstreamApproval: boolean,
  add: (severity: IssueSeverity, message: string, nodeId?: string) => void,
) {
  const role = ROLE_META[config.role];
  if (!config.responsibility.trim()) add('error', `${q}: describe the agent's responsibility.`, id);
  if (!MODEL_OPTIONS.some((m) => m.id === config.model.modelId)) add('error', `${q}: select a supported model.`, id);
  if (!isInRange(config.model.temperature, 0, 1)) add('error', `${q}: temperature must be between 0 and 1.`, id);
  if (!isIntInRange(config.model.maxOutputTokens, 256, 32000)) add('error', `${q}: max output tokens must be 256–32,000.`, id);
  if (!isIntInRange(config.timeoutSeconds, 10, 3600)) add('error', `${q}: timeout must be 10–3600 seconds.`, id);
  if (!isIntInRange(config.maxRetries, 0, 5)) add('error', `${q}: retries must be 0–5.`, id);
  if (!isIntInRange(config.maxToolCalls, 1, 200)) add('error', `${q}: max tool calls must be 1–200.`, id);

  const allowed = ROLE_PERMISSIONS[config.role];
  for (const permissionId of config.permissions) {
    const permission = getPermission(permissionId);
    if (!permission) add('error', `${q}: unknown permission “${permissionId}”.`, id);
    else if (!allowed.includes(permissionId)) add('error', `${q}: ${role.label}s may not hold “${permission.label}”.`, id);
    else if (permission.sensitive && !hasUpstreamApproval)
      add('error', `${q}: “${permission.label}” is sensitive and requires an Approval gate upstream.`, id);
  }

  for (const toolId of config.tools) {
    const tool = getTool(toolId);
    if (!tool) add('error', `${q}: unknown tool “${toolId}”.`, id);
    else if (!tool.roles.includes(config.role)) add('error', `${q}: “${tool.label}” is not available to ${role.label}s.`, id);
  }

  const inputError = checkJsonSchema(config.inputSchema);
  if (inputError) add('error', `${q}: input schema ${inputError}`, id);
  const outputError = checkJsonSchema(config.outputSchema);
  if (outputError) add('error', `${q}: output schema ${outputError}`, id);
}

function hasCycle(ids: string[], outgoing: Map<string, string[]>): boolean {
  const indegree = new Map(ids.map((id) => [id, 0]));
  for (const targets of outgoing.values()) for (const t of targets) indegree.set(t, (indegree.get(t) ?? 0) + 1);
  const queue = ids.filter((id) => indegree.get(id) === 0);
  let visited = 0;
  while (queue.length) {
    const id = queue.shift() as string;
    visited += 1;
    for (const t of outgoing.get(id) ?? []) {
      const next = (indegree.get(t) ?? 0) - 1;
      indegree.set(t, next);
      if (next === 0) queue.push(t);
    }
  }
  return visited !== ids.length;
}
