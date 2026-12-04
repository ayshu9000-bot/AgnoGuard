import { AlertTriangle, Info, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { Product, SourceIssue } from '@/types/domain';
import { ExplanationBox } from './SandboxCard';

const LOOK: Record<SourceIssue['severity'], { icon: typeof XCircle; className: string }> = {
  error: { icon: XCircle, className: 'text-danger' },
  warning: { icon: AlertTriangle, className: 'text-warning' },
  info: { icon: Info, className: 'text-info' },
};

/** Whether the upload has something to explain: a problem found, or intake failed. */
export function hasUploadProblems(product: Product): boolean {
  return (product.sourceIssues?.length ?? 0) > 0 || product.status === 'failed';
}

/** The issues as short lines, for places with little room (e.g. the Live App panel). */
export function UploadProblemList({ issues }: { issues: SourceIssue[] }) {
  return (
    <ul className="space-y-1.5">
      {issues.map((i) => {
        const look = LOOK[i.severity] ?? LOOK.warning;
        const Icon = look.icon;
        return (
          <li key={i.code} className="flex items-start gap-2 text-xs">
            <Icon className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', look.className)} aria-hidden />
            <span>
              <span className="font-semibold text-foreground">{i.title}.</span>{' '}
              <span className="text-muted-foreground">{i.detail}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** What is wrong with the upload, found before any build, and the AI's explanation of it. */
export function UploadProblemsCard({ product }: { product: Product }) {
  if (!hasUploadProblems(product)) return null;
  const issues = product.sourceIssues ?? [];
  return (
    <section aria-label="Problems with the upload" className="space-y-3 rounded-xl border border-warning/40 bg-warning/[0.04] p-4">
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 text-warning" aria-hidden />
        <h2 className="text-sm font-semibold">Problems with the upload</h2>
        <span className="text-xs text-muted-foreground">Found before any build was tried</span>
      </div>
      {issues.length > 0 && <UploadProblemList issues={issues} />}
      <ExplanationBox productId={product.id} explanation={product.intakeExplanation ?? null} subject="intake" />
    </section>
  );
}
