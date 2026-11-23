import { createContext, useContext, useMemo } from 'react';
import { validateWorkflow, type ValidationIssue } from '../workflow/validation';
import { useBuilderStore } from './store';

/** Validation runs once per edit at the builder root and is shared through context. */
export const IssuesContext = createContext<ValidationIssue[]>([]);

export function useWorkflowIssues(): ValidationIssue[] {
  return useContext(IssuesContext);
}

export function useComputedIssues(): ValidationIssue[] {
  const name = useBuilderStore((s) => s.name);
  const version = useBuilderStore((s) => s.version);
  const nodes = useBuilderStore((s) => s.nodes);
  const edges = useBuilderStore((s) => s.edges);
  return useMemo(() => validateWorkflow({ name, version, nodes, edges }), [name, version, nodes, edges]);
}
