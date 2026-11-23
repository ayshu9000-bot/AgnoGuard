import { describe, expect, it } from 'vitest';
import { createAgentData, getTemplate } from './catalog';
import { createExampleWorkflow } from './example';
import { checkConnection, wouldCreateCycle } from './rules';
import { parseWorkflowDefinition } from './schema';
import { WORKFLOW_TEMPLATES } from './templates';
import type { AgnoNodeData, WorkflowDefinition } from './types';
import { checkJsonSchema, validateWorkflow } from './validation';

const errorsOf = (def: WorkflowDefinition) => validateWorkflow(def).filter((i) => i.severity === 'error');
const node = (id: string, data: AgnoNodeData) => ({ id, position: { x: 0, y: 0 }, data });
const template = (id: string) => {
  const t = getTemplate(id);
  if (!t) throw new Error(`missing template ${id}`);
  return t.create();
};

describe('example workflow', () => {
  it('is valid with no errors or warnings', () => {
    expect(validateWorkflow(createExampleWorkflow())).toEqual([]);
  });

  it('round-trips through the definition schema', () => {
    const def = createExampleWorkflow();
    const parsed = parseWorkflowDefinition(JSON.parse(JSON.stringify(def)));
    expect(parsed.ok).toBe(true);
  });
});

describe('workflow templates', () => {
  it.each(WORKFLOW_TEMPLATES.map((t) => [t.id, t] as const))('%s is valid and parses', (_, template) => {
    const def = template.create();
    expect(validateWorkflow(def)).toEqual([]);
    expect(parseWorkflowDefinition(JSON.parse(JSON.stringify(def))).ok).toBe(true);
  });
});

describe('validateWorkflow', () => {
  it('requires name and semantic version', () => {
    const def = { ...createExampleWorkflow(), name: '  ', version: 'v1' };
    const messages = errorsOf(def).map((i) => i.message);
    expect(messages).toContain('Workflow name is required.');
    expect(messages.some((m) => m.includes('semantic versioning'))).toBe(true);
  });

  it('rejects cycles', () => {
    const def = createExampleWorkflow();
    def.edges.push({ id: 'loop', source: 'testing', target: 'planning' });
    expect(errorsOf(def).some((i) => i.message.includes('loop'))).toBe(true);
  });

  it('rejects permissions outside the agent role', () => {
    const def = createExampleWorkflow();
    const planning = def.nodes.find((n) => n.id === 'planning');
    if (planning?.data.kind !== 'agent') throw new Error('fixture');
    planning.data.config.permissions.push('tests:execute');
    expect(errorsOf(def).some((i) => i.nodeId === 'planning' && i.message.includes('may not hold'))).toBe(true);
  });

  it('requires an upstream approval gate for sensitive permissions', () => {
    const deployment = createAgentData('deployment');
    if (deployment.kind !== 'agent') throw new Error('fixture');
    deployment.config.permissions.push('deploy:staging');

    const base = createExampleWorkflow();
    const withoutApproval: WorkflowDefinition = {
      ...base,
      nodes: [...base.nodes, node('deploy', deployment)],
      edges: [...base.edges, { id: 'p-d', source: 'planning', target: 'deploy' }, { id: 'd-e', source: 'deploy', target: 'evidence' }],
    };
    expect(errorsOf(withoutApproval).some((i) => i.nodeId === 'deploy' && i.message.includes('Approval gate'))).toBe(true);

    const withApproval: WorkflowDefinition = {
      ...base,
      nodes: [...base.nodes, node('approve', template('approval')), node('deploy', deployment)],
      edges: [
        ...base.edges,
        { id: 'p-a', source: 'planning', target: 'approve' },
        { id: 'a-d', source: 'approve', target: 'deploy' },
        { id: 'd-e', source: 'deploy', target: 'evidence' },
      ],
    };
    expect(errorsOf(withApproval)).toEqual([]);
  });

  it('requires evidence and a policy engine', () => {
    const def = createExampleWorkflow();
    def.nodes = def.nodes.filter((n) => n.id !== 'policy' && n.id !== 'evidence');
    def.edges = def.edges.filter((e) => !['evidence', 'policy'].includes(e.target) && e.source !== 'evidence');
    const messages = errorsOf(def).map((i) => i.message);
    expect(messages.some((m) => m.includes('Policy engine'))).toBe(true);
    expect(messages.some((m) => m.includes('Evidence collection'))).toBe(true);
  });

  it('flags disallowed connections even if they bypass the canvas', () => {
    const def = createExampleWorkflow();
    def.edges.push({ id: 'bad', source: 'policy', target: 'planning' });
    expect(errorsOf(def).some((i) => i.message.includes('not an allowed connection'))).toBe(true);
  });

  it('requires MCP nodes to allowlist capabilities', () => {
    const def = createExampleWorkflow();
    def.nodes.push(node('mcp', template('mcp-server')));
    def.edges.push({ id: 's-m', source: 'security', target: 'mcp' });
    const mcpErrors = errorsOf(def).filter((i) => i.nodeId === 'mcp');
    expect(mcpErrors.length).toBeGreaterThanOrEqual(2);
  });

  it('rejects invalid execution limits', () => {
    const def = createExampleWorkflow();
    const testing = def.nodes.find((n) => n.id === 'testing');
    if (testing?.data.kind !== 'agent') throw new Error('fixture');
    testing.data.config.timeoutSeconds = Number.NaN;
    testing.data.config.maxRetries = 9;
    const messages = errorsOf(def).map((i) => i.message);
    expect(messages.some((m) => m.includes('timeout'))).toBe(true);
    expect(messages.some((m) => m.includes('retries'))).toBe(true);
  });
});

describe('checkConnection', () => {
  const def = createExampleWorkflow();
  const byId = (id: string) => {
    const n = def.nodes.find((x) => x.id === id);
    if (!n) throw new Error(id);
    return n;
  };

  it('allows agent → agent', () => {
    expect(checkConnection(byId('testing'), byId('security'), def.edges)).toEqual({ ok: true });
  });

  it('rejects self, disallowed kinds, duplicates and cycles', () => {
    expect(checkConnection(byId('planning'), byId('planning'), def.edges).ok).toBe(false);
    expect(checkConnection(byId('policy'), byId('planning'), def.edges).ok).toBe(false);
    expect(checkConnection(byId('planning'), byId('policy'), def.edges).ok).toBe(false);
    expect(checkConnection(byId('planning'), byId('testing'), def.edges).ok).toBe(false);
    expect(checkConnection(byId('testing'), byId('planning'), def.edges).ok).toBe(false);
  });

  it('detects cycles', () => {
    expect(wouldCreateCycle('evidence', 'planning', def.edges)).toBe(true);
    expect(wouldCreateCycle('planning', 'evidence', def.edges)).toBe(false);
  });
});

describe('schema parsing', () => {
  it('rejects a policy that does not fail on missing evidence', () => {
    const def = JSON.parse(JSON.stringify(createExampleWorkflow()));
    def.nodes.find((n: { id: string }) => n.id === 'policy').data.config.failOnMissingEvidence = false;
    expect(parseWorkflowDefinition(def).ok).toBe(false);
  });

  it('rejects unknown fields', () => {
    const def = JSON.parse(JSON.stringify(createExampleWorkflow()));
    def.nodes[0].data.config.command = 'rm -rf /';
    expect(parseWorkflowDefinition(def).ok).toBe(false);
  });
});

describe('checkJsonSchema', () => {
  it('accepts object schemas and rejects others', () => {
    expect(checkJsonSchema('{"type":"object"}')).toBeNull();
    expect(checkJsonSchema('{')).not.toBeNull();
    expect(checkJsonSchema('[]')).not.toBeNull();
    expect(checkJsonSchema('{"type":"string"}')).not.toBeNull();
  });
});
