import { useReactFlow } from '@xyflow/react';
import { AlertCircle, AlertTriangle, CheckCircle2, X } from 'lucide-react';
import { useWorkflowIssues } from './issues';
import { useBuilderStore } from './store';

export function IssuesPanel() {
  const issues = useWorkflowIssues();
  const setIssuesOpen = useBuilderStore((s) => s.setIssuesOpen);
  const selectNode = useBuilderStore((s) => s.selectNode);
  const { fitView } = useReactFlow();

  const sorted = [...issues].sort((a, b) => (a.severity === b.severity ? 0 : a.severity === 'error' ? -1 : 1));

  const focusNode = (nodeId: string) => {
    selectNode(nodeId);
    void fitView({ nodes: [{ id: nodeId }], duration: 300, maxZoom: 1.2, padding: 0.6 });
  };

  return (
    <section aria-label="Validation results" className="w-[360px] max-w-[calc(100vw-2rem)] rounded-lg border bg-card shadow-pop animate-fade-in">
      <header className="flex items-center justify-between border-b px-3 py-2">
        <h3 className="text-sm font-semibold">Validation</h3>
        <button
          type="button"
          onClick={() => setIssuesOpen(false)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Close validation results"
        >
          <X className="h-4 w-4" />
        </button>
      </header>
      {sorted.length === 0 ? (
        <div className="flex items-center gap-2 px-3 py-3 text-sm text-success">
          <CheckCircle2 className="h-4 w-4" aria-hidden /> The workflow is valid and ready to save.
        </div>
      ) : (
        <ul className="max-h-64 divide-y overflow-y-auto">
          {sorted.map((issue) => {
            const Icon = issue.severity === 'error' ? AlertCircle : AlertTriangle;
            const body = (
              <>
                <Icon className={issue.severity === 'error' ? 'mt-0.5 h-3.5 w-3.5 shrink-0 text-danger' : 'mt-0.5 h-3.5 w-3.5 shrink-0 text-warning'} aria-hidden />
                <span className="sr-only">{issue.severity}:</span>
                <span>{issue.message}</span>
              </>
            );
            return (
              <li key={issue.id}>
                {issue.nodeId ? (
                  <button
                    type="button"
                    onClick={() => focusNode(issue.nodeId as string)}
                    className="flex w-full items-start gap-2 px-3 py-2 text-left text-xs hover:bg-muted/60"
                  >
                    {body}
                  </button>
                ) : (
                  <div className="flex items-start gap-2 px-3 py-2 text-xs">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
