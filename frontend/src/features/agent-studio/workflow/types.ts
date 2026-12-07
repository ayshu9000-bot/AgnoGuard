import type { Edge, Node } from '@xyflow/react';

/**
 * Workflow definitions are declarative and versionable. They describe WHAT should
 * happen; the AgnoGuard orchestrator decides HOW and executes approved definitions.
 * Nothing in a definition is executable code.
 */

export const NODE_KINDS = ['agent', 'tool', 'mcp', 'condition', 'approval', 'evidence', 'policy'] as const;
export type NodeKind = (typeof NODE_KINDS)[number];

export const AGENT_ROLES = ['planning', 'testing', 'security', 'deployment'] as const;
export type AgentRole = (typeof AGENT_ROLES)[number];

export const CONDITION_OPERATORS = ['equals', 'not_equals', 'greater_than', 'less_than', 'contains'] as const;
export type ConditionOperator = (typeof CONDITION_OPERATORS)[number];

export type ModelConfig = {
  /** Reference to a backend-managed model. Credentials never live in the workflow. */
  modelId: string;
  temperature: number;
  maxOutputTokens: number;
};

export type AgentConfig = {
  role: AgentRole;
  responsibility: string;
  model: ModelConfig;
  /** Tools the agent may call; restricted to tools permitted for its role. */
  tools: string[];
  /** Scoped permissions; restricted to the role allowlist. Never a wildcard. */
  permissions: string[];
  /** JSON Schema (as text) describing the agent's input contract. */
  inputSchema: string;
  /** JSON Schema (as text) describing the agent's output contract. */
  outputSchema: string;
  timeoutSeconds: number;
  maxRetries: number;
  maxToolCalls: number;
};

export type ToolConfig = {
  /** References a tool adapter registered in the AgnoGuard adapter framework. */
  toolId: string;
  requiresApproval: boolean;
};

export type McpConfig = {
  /** Identifier of an MCP server registered under Integrations. */
  serverId: string;
  transport: 'http' | 'stdio';
  /** Explicit allowlist of MCP capabilities; nothing is granted by default. */
  allowedCapabilities: string[];
};

export type ConditionConfig = {
  field: string;
  operator: ConditionOperator;
  value: string;
};

export type ApprovalConfig = {
  approverRole: string;
  instructions: string;
  expiresAfterHours: number;
};

export type EvidenceConfig = {
  requiredArtifacts: string[];
  retentionDays: number;
};

export type PolicyConfig = {
  policyId: string;
  /** Locked: missing evidence can never produce a PASS verdict. */
  failOnMissingEvidence: true;
  /** A failed tool yields FAIL or INCONCLUSIVE — never PASS. */
  treatToolFailureAs: 'fail' | 'inconclusive';
};

type NodeDataOf<K extends NodeKind, C> = {
  kind: K;
  templateId: string;
  label: string;
  description: string;
  config: C;
};

export type AgnoNodeData =
  | NodeDataOf<'agent', AgentConfig>
  | NodeDataOf<'tool', ToolConfig>
  | NodeDataOf<'mcp', McpConfig>
  | NodeDataOf<'condition', ConditionConfig>
  | NodeDataOf<'approval', ApprovalConfig>
  | NodeDataOf<'evidence', EvidenceConfig>
  | NodeDataOf<'policy', PolicyConfig>;

export type NodeConfig = AgnoNodeData['config'];

export type AgnoNode = Node<AgnoNodeData, 'agno'>;
export type AgnoEdge = Edge;

export type WorkflowDefinition = {
  schemaVersion: 1;
  id: string;
  name: string;
  version: string;
  updatedAt: string;
  nodes: Array<{ id: string; position: { x: number; y: number }; data: AgnoNodeData }>;
  edges: Array<{ id: string; source: string; target: string }>;
};
