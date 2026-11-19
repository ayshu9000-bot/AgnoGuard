import { createId } from '@/lib/id';
import { createAgentData, getTemplate } from './catalog';
import type { AgnoNodeData, WorkflowDefinition } from './types';

function templateData(templateId: string): AgnoNodeData {
  const template = getTemplate(templateId);
  if (!template) throw new Error(`Unknown template ${templateId}`);
  return template.create();
}

/**
 * Illustrative, editable example:
 * Planning Agent → (Testing Agent ∥ Security Agent) → Evidence collection → Policy engine.
 * It is a definition only — opening it does not execute anything.
 */
export function createExampleWorkflow(): WorkflowDefinition {
  const evidence = templateData('evidence');
  if (evidence.kind === 'evidence') {
    evidence.config.requiredArtifacts = ['test-report', 'coverage-report', 'sast-report', 'sca-report'];
  }

  return {
    schemaVersion: 1,
    id: createId('wf'),
    name: 'Release readiness assessment',
    version: '0.1.0',
    updatedAt: new Date().toISOString(),
    nodes: [
      { id: 'planning', position: { x: 0, y: 120 }, data: createAgentData('planning') },
      { id: 'testing', position: { x: 320, y: 0 }, data: createAgentData('testing') },
      { id: 'security', position: { x: 320, y: 240 }, data: createAgentData('security') },
      { id: 'evidence', position: { x: 640, y: 120 }, data: evidence },
      { id: 'policy', position: { x: 940, y: 120 }, data: templateData('policy') },
    ],
    edges: [
      { id: 'e-planning-testing', source: 'planning', target: 'testing' },
      { id: 'e-planning-security', source: 'planning', target: 'security' },
      { id: 'e-testing-evidence', source: 'testing', target: 'evidence' },
      { id: 'e-security-evidence', source: 'security', target: 'evidence' },
      { id: 'e-evidence-policy', source: 'evidence', target: 'policy' },
    ],
  };
}
