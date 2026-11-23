import { memo } from 'react';
import type { NodeProps } from '@xyflow/react';
import { Lock } from 'lucide-react';
import { NodeChip, NodeShell } from '../components/NodeShell';
import { APPROVER_ROLES, POLICIES, ROLE_META, getModelLabel, getPermission, getTool } from '../workflow/catalog';
import { hasInput, hasOutput } from '../workflow/rules';
import type { AgnoNode, AgnoNodeData } from '../workflow/types';
import { useWorkflowIssues } from './issues';

const OPERATOR_SYMBOL = { equals: '=', not_equals: '≠', greater_than: '>', less_than: '<', contains: '∋' } as const;

function subtitle(data: AgnoNodeData): string {
  switch (data.kind) {
    case 'agent':
      return `${ROLE_META[data.config.role].label} · ${getModelLabel(data.config.model.modelId)}`;
    case 'tool':
      return getTool(data.config.toolId)?.integrationType ?? 'Unknown tool';
    case 'mcp':
      return data.config.serverId || 'Server not selected';
    case 'condition':
      return `${data.config.field} ${OPERATOR_SYMBOL[data.config.operator]} ${data.config.value || '…'}`;
    case 'approval':
      return `Approver: ${APPROVER_ROLES.find((r) => r.id === data.config.approverRole)?.label ?? 'not set'}`;
    case 'evidence':
      return `${data.config.requiredArtifacts.length} required artifact${data.config.requiredArtifacts.length === 1 ? '' : 's'}`;
    case 'policy':
      return POLICIES.find((p) => p.id === data.config.policyId)?.label ?? 'Policy not selected';
  }
}

function chips(data: AgnoNodeData) {
  if (data.kind === 'agent') {
    const sensitive = data.config.permissions.some((p) => getPermission(p)?.sensitive);
    return (
      <>
        <NodeChip>{data.config.tools.length} tools</NodeChip>
        <NodeChip>{data.config.permissions.length} permissions</NodeChip>
        {sensitive && (
          <NodeChip tone="warning">
            <Lock className="h-2.5 w-2.5" aria-hidden /> sensitive
          </NodeChip>
        )}
      </>
    );
  }
  if (data.kind === 'tool' && data.config.requiresApproval) return <NodeChip tone="warning">approval required</NodeChip>;
  if (data.kind === 'mcp') return <NodeChip>{data.config.allowedCapabilities.length} capabilities allowed</NodeChip>;
  if (data.kind === 'policy') return <NodeChip>missing evidence ⇒ no PASS</NodeChip>;
  return null;
}

export const WorkflowNode = memo(function WorkflowNode({ id, data, selected }: NodeProps<AgnoNode>) {
  const issues = useWorkflowIssues();
  let errors = 0;
  let warnings = 0;
  for (const issue of issues) {
    if (issue.nodeId !== id) continue;
    if (issue.severity === 'error') errors += 1;
    else warnings += 1;
  }

  return (
    <NodeShell
      kind={data.kind}
      title={data.label}
      subtitle={subtitle(data)}
      selected={selected}
      hasInput={hasInput(data.kind)}
      hasOutput={hasOutput(data.kind)}
      errorCount={errors}
      warningCount={warnings}
      footer={chips(data)}
    />
  );
});
