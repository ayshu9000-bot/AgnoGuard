import type { TestRun } from '@/types/domain';
import { cn } from '@/lib/utils';

const BORDER = { info: 'border-info/40', success: 'border-success/40', warning: 'border-warning/50', danger: 'border-danger/50' } as const;

/**
 * A run that could not start or could not finish: what happened, why and what to do, in plain words, with the
 * tool's own message one click away. It is never shown as a pass.
 */
export function RunGuidance({ run }: { run: TestRun }) {
  const g = run.guidance;
  if (!g || run.status === 'needs-input') return null;
  const technical = [run.statusDetail, run.error].filter(Boolean).join('\n');
  return (
    <section aria-label="What happened" className={cn('space-y-1.5 rounded-lg border border-l-4 bg-card p-3', BORDER[g.tone])}>
      <p className="text-sm font-semibold">{g.what}</p>
      {g.why && (
        <p className="text-xs text-muted-foreground">
          <span className="font-medium text-foreground">Why: </span>
          {g.why}
        </p>
      )}
      {g.fix && (
        <p className="text-xs">
          <span className="font-medium">What to do: </span>
          {g.fix}
        </p>
      )}
      <p className="text-[11px] text-muted-foreground">Nothing is marked as passed when a check does not finish.</p>
      {technical && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">Technical details</summary>
          <pre className="mt-1 whitespace-pre-wrap break-words rounded bg-muted/40 p-2 font-mono text-[11px]">{technical}</pre>
        </details>
      )}
    </section>
  );
}
