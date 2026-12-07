import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { Input } from 'antd';
import { useNewAssessment } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Notice } from '@/components/ui/feedback';
import { LiveExecutionMonitor } from '@/features/assessment/LiveExecutionMonitor';
import { EMAIL_PATTERN, KIND_CHECKS, KINDS, type AssessmentKind } from '@/features/products/ChecksPicker';
import { ReportPanel } from '@/features/products/ReportPanel';
import type { Product } from '@/types/domain';
import { cn } from '@/lib/utils';

const TONE: Record<string, BadgeTone> = { done: 'success', running: 'info', failed: 'danger', blocked: 'warning', 'needs-input': 'warning' };

/** Three choices. Picking one starts all of its checks at once and reports them together. */
export function AutonomousAssessmentPanel({ product }: { product: Product }) {
  const assessment = product.assessment;
  const start = useNewAssessment(product.id);
  const [email, setEmail] = useState(assessment?.ownerEmail ?? '');
  const ready = product.status === 'ready';
  const running = assessment?.status === 'running';
  const emailOk = EMAIL_PATTERN.test(email.trim());

  const isMobile =
    product.discovery?.applicationType === 'mobile-app' ||
    product.discovery?.applicationType === 'mobile-artifact';

  const run = (kind: AssessmentKind) => start.mutate({ checks: KIND_CHECKS[kind], ownerEmail: email.trim() });

  return (
    <div className="space-y-3 rounded-lg border bg-card p-4">
      {isMobile && (
        <div className="rounded-md border border-info/30 bg-info/5 px-3 py-2 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">How mobile testing works:</span>{' '}
          <strong>UI</strong> runs Maestro flows on an Android emulator or connected device (hybrid source apps test their web view in a browser; <code className="font-mono">.aab</code> and iOS <code className="font-mono">.ipa</code> are not supported for UI).{' '}
          <strong>API &amp; Performance</strong> require adding your backend URL in <strong>Live URL</strong>.{' '}
          <strong>Security &amp; Deployment</strong> run directly on the uploaded files without starting the app.
        </div>
      )}
      <EditOnly>
        {!assessment?.ownerEmail && (
          <Input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email for the report" type="email" />
        )}
        <div className="grid gap-2 sm:grid-cols-3">
          {KINDS.map(({ kind, label, hint, icon: Icon }) => (
            <button
              key={kind}
              type="button"
              disabled={!ready || !emailOk || running || start.isPending}
              onClick={() => run(kind)}
              className={cn('flex flex-col items-start gap-1 rounded-md border p-3 text-left hover:border-primary/50 hover:bg-muted/40', 'disabled:cursor-not-allowed disabled:opacity-50')}
            >
              <Icon className="h-4 w-4 text-primary" aria-hidden />
              <span className="text-sm font-medium">{label}</span>
              <span className="text-xs text-muted-foreground">{hint}</span>
            </button>
          ))}
        </div>
      </EditOnly>
      {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
      {running && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> Checks are running. You can start another when they finish.
        </p>
      )}

      {assessment && (
        <>
          <ul className="divide-y rounded-md border">
            {assessment.checks.map((c) => (
              <li key={c.key} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
                <span className="w-28 shrink-0 font-medium">{c.label}</span>
                <Badge tone={TONE[c.status] ?? 'neutral'}>{c.status}</Badge>
                <span className="min-w-0 flex-1 text-xs text-muted-foreground">{c.reason}</span>
                {c.runId && (
                  <Link to={`/runs/${c.runId}`} className="text-xs text-primary hover:underline">
                    Details
                  </Link>
                )}
              </li>
            ))}
          </ul>
          <ReportPanel assessment={assessment} />
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">Agent activity</summary>
            <LiveExecutionMonitor assessmentId={assessment.id} productId={product.id} />
          </details>
        </>
      )}
    </div>
  );
}
