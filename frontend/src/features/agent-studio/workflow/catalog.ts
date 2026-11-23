import type { AgentConfig, AgentRole, AgnoNodeData, NodeKind } from './types';

/*
 * Catalog of building blocks available in the Workflow Builder.
 *
 * Tool, permission, policy and MCP identifiers are PLACEHOLDERS that must be mapped
 * to the AgnoGuard adapter registry, RBAC model and policy engine once the backend
 * is connected (see docs/api-contract.md). Keeping them in one file makes that
 * reconciliation a single change.
 */

// ── Models ───────────────────────────────────────────────────────────────────
export const MODEL_OPTIONS = [
  { id: 'claude-opus-5-5', label: 'Claude Opus 5.5', hint: 'Deepest reasoning — planning and security review' },
  { id: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5', hint: 'Balanced capability and speed' },
  { id: 'claude-haiku-5-5', label: 'Claude Haiku 5.5', hint: 'Fastest, lowest cost' },
] as const;

export function getModelLabel(id: string): string {
  return MODEL_OPTIONS.find((m) => m.id === id)?.label ?? id;
}

// ── Permissions ──────────────────────────────────────────────────────────────
export type PermissionMeta = { id: string; label: string; description: string; sensitive: boolean };

export const PERMISSIONS: readonly PermissionMeta[] = [
  { id: 'repo:read', label: 'Read repository', description: 'Read source code and configuration.', sensitive: false },
  { id: 'artifacts:read', label: 'Read build artifacts', description: 'Read build outputs and manifests.', sensitive: false },
  { id: 'tests:execute', label: 'Execute tests', description: 'Run test suites through approved adapters.', sensitive: false },
  { id: 'scanners:execute', label: 'Execute scanners', description: 'Run security scanners through approved adapters.', sensitive: false },
  { id: 'findings:write', label: 'Record findings', description: 'Create findings on the assessed product.', sensitive: false },
  { id: 'evidence:write', label: 'Record evidence', description: 'Attach artifacts to the evidence store.', sensitive: false },
  { id: 'deploy:staging', label: 'Deploy to staging', description: 'Trigger deployment to the staging environment.', sensitive: true },
  { id: 'deploy:production', label: 'Deploy to production', description: 'Trigger deployment to production.', sensitive: true },
];

export function getPermission(id: string): PermissionMeta | undefined {
  return PERMISSIONS.find((p) => p.id === id);
}

/** Role allowlists. An agent can never hold a permission outside its role's list. */
export const ROLE_PERMISSIONS: Record<AgentRole, readonly string[]> = {
  planning: ['repo:read', 'artifacts:read'],
  testing: ['repo:read', 'artifacts:read', 'tests:execute', 'findings:write', 'evidence:write'],
  security: ['repo:read', 'artifacts:read', 'scanners:execute', 'findings:write', 'evidence:write'],
  deployment: ['artifacts:read', 'evidence:write', 'deploy:staging', 'deploy:production'],
};

// ── Tools (adapter framework) ────────────────────────────────────────────────
export type ToolMeta = {
  id: string;
  label: string;
  integrationType: string;
  capabilities: string[];
  roles: readonly AgentRole[];
  summary: string;
};

export const TOOLS: readonly ToolMeta[] = [
  {
    id: 'repo-inspector',
    label: 'Repository inspector',
    integrationType: 'Source control',
    capabilities: ['list-changes', 'read-manifests'],
    roles: ['planning'],
    summary: 'Reads changed modules and dependency manifests.',
  },
  {
    id: 'unit-test-runner',
    label: 'Test runner',
    integrationType: 'Testing',
    capabilities: ['unit-tests', 'integration-tests', 'coverage'],
    roles: ['testing'],
    summary: 'Runs unit and integration suites; reports coverage.',
  },
  {
    id: 'e2e-browser-tests',
    label: 'Browser E2E tests',
    integrationType: 'Testing',
    capabilities: ['e2e-tests', 'screenshots'],
    roles: ['testing'],
    summary: 'Runs end-to-end browser journeys.',
  },
  {
    id: 'sast-scanner',
    label: 'Static analysis (SAST)',
    integrationType: 'Security',
    capabilities: ['code-scan'],
    roles: ['security'],
    summary: 'Scans source code for vulnerabilities.',
  },
  {
    id: 'dependency-scanner',
    label: 'Dependency scan (SCA)',
    integrationType: 'Security',
    capabilities: ['dependency-audit', 'sbom'],
    roles: ['security'],
    summary: 'Audits third-party dependencies for known CVEs.',
  },
  {
    id: 'dast-scanner',
    label: 'Dynamic scan (DAST)',
    integrationType: 'Security',
    capabilities: ['http-scan'],
    roles: ['security'],
    summary: 'Probes a running environment for vulnerabilities.',
  },
  {
    id: 'deployment-check',
    label: 'Deployment readiness check',
    integrationType: 'Deployment',
    capabilities: ['config-diff', 'rollback-plan'],
    roles: ['deployment'],
    summary: 'Verifies configuration, migrations and rollback plan.',
  },
];

export function getTool(id: string): ToolMeta | undefined {
  return TOOLS.find((t) => t.id === id);
}

// ── Governance vocabularies ──────────────────────────────────────────────────
export const APPROVER_ROLES = [
  { id: 'engineering-lead', label: 'Engineering lead' },
  { id: 'security-lead', label: 'Security lead' },
  { id: 'release-manager', label: 'Release manager' },
] as const;

export const EVIDENCE_ARTIFACTS = [
  { id: 'test-report', label: 'Test report' },
  { id: 'coverage-report', label: 'Coverage report' },
  { id: 'sast-report', label: 'SAST report' },
  { id: 'sca-report', label: 'Dependency (SCA) report' },
  { id: 'dast-report', label: 'DAST report' },
  { id: 'sbom', label: 'Software bill of materials' },
  { id: 'deployment-checklist', label: 'Deployment checklist' },
] as const;

export const POLICIES = [
  { id: 'release-readiness-v1', label: 'Release readiness v1', description: 'Tests pass, no critical/high findings, evidence complete.' },
  { id: 'security-baseline-v1', label: 'Security baseline v1', description: 'No critical findings; SAST and SCA evidence present.' },
] as const;

// ── Agent roles ──────────────────────────────────────────────────────────────
export const ROLE_META: Record<AgentRole, { label: string; responsibility: string; description: string }> = {
  planning: {
    label: 'Planning Agent',
    responsibility: 'Analyse the product and objectives, then propose an assessment plan for approval.',
    description: 'Turns objectives into a concrete, reviewable plan and hands work to specialists.',
  },
  testing: {
    label: 'Testing Agent',
    responsibility: 'Execute the planned test suites and report results with evidence.',
    description: 'Runs functional, regression and end-to-end tests through approved adapters.',
  },
  security: {
    label: 'Security Agent',
    responsibility: 'Run the planned security scans and record findings with evidence.',
    description: 'Performs static, dependency and dynamic security analysis.',
  },
  deployment: {
    label: 'Deployment Agent',
    responsibility: 'Verify deployment readiness and, only when approved, execute the deployment.',
    description: 'Checks configuration and rollback plans; deploys only behind an approval gate.',
  },
};

const schema = (value: object) => JSON.stringify(value, null, 2);

const AGENT_DEFAULTS: Record<AgentRole, Omit<AgentConfig, 'role' | 'responsibility'>> = {
  planning: {
    model: { modelId: 'claude-opus-5-5', temperature: 0.2, maxOutputTokens: 4096 },
    tools: ['repo-inspector'],
    permissions: ['repo:read', 'artifacts:read'],
    inputSchema: schema({
      type: 'object',
      required: ['productId', 'objectives'],
      properties: { productId: { type: 'string' }, objectives: { type: 'array', items: { type: 'string' } } },
    }),
    outputSchema: schema({ type: 'object', required: ['plan'], properties: { plan: { type: 'array', items: { type: 'object' } } } }),
    timeoutSeconds: 300,
    maxRetries: 1,
    maxToolCalls: 20,
  },
  testing: {
    model: { modelId: 'claude-sonnet-5-5', temperature: 0, maxOutputTokens: 4096 },
    tools: ['unit-test-runner', 'e2e-browser-tests'],
    permissions: ['repo:read', 'tests:execute', 'findings:write', 'evidence:write'],
    inputSchema: schema({ type: 'object', required: ['planStep'], properties: { planStep: { type: 'object' }, buildRef: { type: 'string' } } }),
    outputSchema: schema({
      type: 'object',
      required: ['results', 'evidenceRefs'],
      properties: { results: { type: 'array' }, evidenceRefs: { type: 'array', items: { type: 'string' } } },
    }),
    timeoutSeconds: 1800,
    maxRetries: 2,
    maxToolCalls: 50,
  },
  security: {
    model: { modelId: 'claude-opus-5-5', temperature: 0, maxOutputTokens: 4096 },
    tools: ['sast-scanner', 'dependency-scanner'],
    permissions: ['repo:read', 'scanners:execute', 'findings:write', 'evidence:write'],
    inputSchema: schema({ type: 'object', required: ['planStep'], properties: { planStep: { type: 'object' } } }),
    outputSchema: schema({
      type: 'object',
      required: ['findings', 'evidenceRefs'],
      properties: { findings: { type: 'array' }, evidenceRefs: { type: 'array', items: { type: 'string' } } },
    }),
    timeoutSeconds: 1800,
    maxRetries: 1,
    maxToolCalls: 40,
  },
  deployment: {
    model: { modelId: 'claude-sonnet-5-5', temperature: 0, maxOutputTokens: 2048 },
    tools: ['deployment-check'],
    // Deliberately no deploy permissions by default — they must be granted explicitly
    // and require an upstream approval gate.
    permissions: ['artifacts:read', 'evidence:write'],
    inputSchema: schema({ type: 'object', required: ['artifactRef'], properties: { artifactRef: { type: 'string' } } }),
    outputSchema: schema({ type: 'object', required: ['ready'], properties: { ready: { type: 'boolean' }, blockers: { type: 'array' } } }),
    timeoutSeconds: 600,
    maxRetries: 0,
    maxToolCalls: 10,
  },
};

export function createAgentData(role: AgentRole): AgnoNodeData {
  const meta = ROLE_META[role];
  const defaults = AGENT_DEFAULTS[role];
  return {
    kind: 'agent',
    templateId: `agent-${role}`,
    label: meta.label,
    description: meta.description,
    config: {
      role,
      responsibility: meta.responsibility,
      ...structuredClone(defaults),
    },
  };
}

// ── Node templates (left panel) ──────────────────────────────────────────────
export type TemplateCategory = 'Agents' | 'Tools' | 'MCP' | 'Logic' | 'Governance';

export type NodeTemplate = {
  templateId: string;
  kind: NodeKind;
  category: TemplateCategory;
  label: string;
  summary: string;
  create: () => AgnoNodeData;
};

const agentTemplates: NodeTemplate[] = (['planning', 'testing', 'security', 'deployment'] as const).map((role): NodeTemplate => ({
  templateId: `agent-${role}`,
  kind: 'agent',
  category: 'Agents',
  label: ROLE_META[role].label,
  summary: ROLE_META[role].description,
  create: () => createAgentData(role),
}));

const toolTemplates: NodeTemplate[] = TOOLS.filter((t) => t.id !== 'repo-inspector').map((tool): NodeTemplate => ({
  templateId: `tool-${tool.id}`,
  kind: 'tool',
  category: 'Tools',
  label: tool.label,
  summary: tool.summary,
  create: () => ({
    kind: 'tool',
    templateId: `tool-${tool.id}`,
    label: tool.label,
    description: tool.summary,
    config: { toolId: tool.id, requiresApproval: false },
  }),
}));

export const NODE_TEMPLATES: readonly NodeTemplate[] = [
  ...agentTemplates,
  ...toolTemplates,
  {
    templateId: 'mcp-server',
    kind: 'mcp',
    category: 'MCP',
    label: 'MCP server',
    summary: 'Grant the upstream agent selected capabilities of a registered MCP server.',
    create: () => ({
      kind: 'mcp',
      templateId: 'mcp-server',
      label: 'MCP server',
      description: 'Model Context Protocol integration. Capabilities must be allowlisted explicitly.',
      config: { serverId: '', transport: 'http', allowedCapabilities: [] },
    }),
  },
  {
    templateId: 'condition',
    kind: 'condition',
    category: 'Logic',
    label: 'Condition',
    summary: 'Route the flow based on a declarative comparison.',
    create: () => ({
      kind: 'condition',
      templateId: 'condition',
      label: 'Condition',
      description: 'Continues only when the comparison holds.',
      config: { field: 'findings.critical', operator: 'equals', value: '0' },
    }),
  },
  {
    templateId: 'approval',
    kind: 'approval',
    category: 'Logic',
    label: 'Approval gate',
    summary: 'Pause until an authorised person approves the next step.',
    create: () => ({
      kind: 'approval',
      templateId: 'approval',
      label: 'Approval gate',
      description: 'Human approval enforced by the backend.',
      config: { approverRole: 'release-manager', instructions: '', expiresAfterHours: 24 },
    }),
  },
  {
    templateId: 'evidence',
    kind: 'evidence',
    category: 'Governance',
    label: 'Evidence collection',
    summary: 'Record required artifacts in the evidence store.',
    create: () => ({
      kind: 'evidence',
      templateId: 'evidence',
      label: 'Evidence collection',
      description: 'Collects and retains the artifacts the policy requires.',
      config: { requiredArtifacts: ['test-report'], retentionDays: 365 },
    }),
  },
  {
    templateId: 'policy',
    kind: 'policy',
    category: 'Governance',
    label: 'Policy engine',
    summary: 'Evaluate evidence against a policy and issue the verdict.',
    create: () => ({
      kind: 'policy',
      templateId: 'policy',
      label: 'Policy engine',
      description: 'Issues PASS, FAIL or INCONCLUSIVE.',
      config: { policyId: 'release-readiness-v1', failOnMissingEvidence: true, treatToolFailureAs: 'inconclusive' },
    }),
  },
];

export const TEMPLATE_CATEGORIES: readonly TemplateCategory[] = ['Agents', 'Tools', 'MCP', 'Logic', 'Governance'];

export function getTemplate(templateId: string): NodeTemplate | undefined {
  return NODE_TEMPLATES.find((t) => t.templateId === templateId);
}
