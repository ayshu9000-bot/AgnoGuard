import { createId } from '@/lib/id';
import { createAgentData, getTemplate } from './catalog';
import { createExampleWorkflow } from './example';
import type { AgnoNodeData, WorkflowDefinition } from './types';

/*
 * Reusable starting points. Each template is a plain workflow definition that
 * passes validation with no errors; loading one never executes anything.
 */

function nodeData(templateId: string): AgnoNodeData {
  const template = getTemplate(templateId);
  if (!template) throw new Error(`Unknown node template ${templateId}`);
  return template.create();
}

function definition(name: string, nodes: WorkflowDefinition['nodes'], edges: Array<[string, string]>): WorkflowDefinition {
  return {
    schemaVersion: 1,
    id: createId('wf'),
    name,
    version: '0.1.0',
    updatedAt: new Date().toISOString(),
    nodes,
    edges: edges.map(([source, target]) => ({ id: `e-${source}-${target}`, source, target })),
  };
}

function securityBaseline(): WorkflowDefinition {
  const evidence = nodeData('evidence');
  if (evidence.kind === 'evidence') evidence.config.requiredArtifacts = ['sast-report', 'sca-report'];
  const policy = nodeData('policy');
  if (policy.kind === 'policy') policy.config.policyId = 'security-baseline-v1';

  return definition(
    'Security baseline',
    [
      { id: 'planning', position: { x: 0, y: 0 }, data: createAgentData('planning') },
      { id: 'security', position: { x: 320, y: 0 }, data: createAgentData('security') },
      { id: 'evidence', position: { x: 640, y: 0 }, data: evidence },
      { id: 'policy', position: { x: 940, y: 0 }, data: policy },
    ],
    [
      ['planning', 'security'],
      ['security', 'evidence'],
      ['evidence', 'policy'],
    ],
  );
}

function gatedDeployment(): WorkflowDefinition {
  const deployment = createAgentData('deployment');
  if (deployment.kind === 'agent') deployment.config.permissions = [...deployment.config.permissions, 'deploy:staging'];
  const evidence = nodeData('evidence');
  if (evidence.kind === 'evidence') evidence.config.requiredArtifacts = ['test-report', 'deployment-checklist'];

  return definition(
    'Gated staging deployment',
    [
      { id: 'planning', position: { x: 0, y: 120 }, data: createAgentData('planning') },
      { id: 'testing', position: { x: 320, y: 0 }, data: createAgentData('testing') },
      { id: 'approval', position: { x: 320, y: 240 }, data: nodeData('approval') },
      { id: 'deployment', position: { x: 640, y: 240 }, data: deployment },
      { id: 'evidence', position: { x: 960, y: 120 }, data: evidence },
      { id: 'policy', position: { x: 1260, y: 120 }, data: nodeData('policy') },
    ],
    [
      ['planning', 'testing'],
      ['planning', 'approval'],
      ['approval', 'deployment'],
      ['testing', 'evidence'],
      ['deployment', 'evidence'],
      ['evidence', 'policy'],
    ],
  );
}

export interface WorkflowTemplate {
  id: string;
  name: string;
  description: string;
  create: () => WorkflowDefinition;
}

export const WORKFLOW_TEMPLATES: readonly WorkflowTemplate[] = [
  {
    id: 'release-readiness',
    name: 'Release readiness assessment',
    description: 'Planning hands off to Testing and Security in parallel; evidence feeds the release-readiness policy.',
    create: createExampleWorkflow,
  },
  {
    id: 'security-baseline',
    name: 'Security baseline',
    description: 'Planning → Security → evidence (SAST, SCA) → security-baseline policy.',
    create: securityBaseline,
  },
  {
    id: 'gated-deployment',
    name: 'Gated staging deployment',
    description: 'Tests run in parallel with a human approval gate; only then may the Deployment Agent deploy to staging.',
    create: gatedDeployment,
  },
];
