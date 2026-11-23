import { FileText, Loader2, RefreshCw } from 'lucide-react';
import { useRebuildReport } from '@/api/queries';
import { describeError } from '@/api/errors';
import { productService } from '@/api/services';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import { EditOnly } from '@/components/shared/EditOnly';
import type { AssessmentReport, ProductAssessment, Verdict } from '@/types/domain';

const VERDICT: Record<Verdict, { label: string; tone: BadgeTone }> = {
  pass: { label: 'PASS', tone: 'success' },
  fail: { label: 'FAIL', tone: 'danger' },
  inconclusive: { label: 'INCONCLUSIVE', tone: 'warning' },
};

const BUILDING: AssessmentReport['status'][] = ['waiting', 'queued', 'building'];

/** The latest report: verdict (fixed rules, not AI), reasons, and the HTML/PDF files. */
export function ReportPanel({ assessment }: { assessment: ProductAssessment }) {
  const report = assessment.report;
  const rebuild = useRebuildReport();
  if (!report) return null;
  const building = BUILDING.includes(report.status);
  const running = assessment.status === 'running';
  const verdict = report.verdict ? VERDICT[report.verdict] : null;

  return (
    <div className="border-t px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium">Report</span>
          {building ? (
            <Badge tone="info">
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden /> Building
            </Badge>
          ) : report.status === 'failed' ? (
            <Badge tone="danger">Failed</Badge>
          ) : (
            verdict && <Badge tone={verdict.tone}>{verdict.label}</Badge>
          )}
          <span className="text-xs text-muted-foreground">
            v{report.version}
            {report.status === 'done' && !report.current && ' · out of date'}
          </span>
        </div>
        <div className="flex items-center gap-2">
          {report.status === 'done' &&
            report.files.map((f) => (
              <a
                key={f.kind}
                href={productService.reportUrl(report.id, f.kind)}
                target="_blank"
                rel="noreferrer"
                title={`SHA-256 ${f.sha256}`}
                className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
              >
                <FileText className="h-3.5 w-3.5" aria-hidden /> {f.kind.toUpperCase()}
              </a>
            ))}
          {!building && !running && (
            <EditOnly>
              <Button variant="outline" size="sm" disabled={rebuild.isPending} onClick={() => rebuild.mutate(assessment.id)}>
                <RefreshCw className={rebuild.isPending ? 'animate-spin' : undefined} /> Rebuild
              </Button>
            </EditOnly>
          )}
        </div>
      </div>
      {report.status === 'done' && report.reasons.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
          {report.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      {report.status === 'done' && report.pdfError && <p className="mt-1 text-xs text-muted-foreground">No PDF: {report.pdfError}</p>}
      {rebuild.isError && <Notice tone="danger" title={describeError(rebuild.error).message} className="mt-2" />}
    </div>
  );
}
