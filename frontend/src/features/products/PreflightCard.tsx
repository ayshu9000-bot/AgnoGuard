import { CheckCircle2, ClipboardCheck, KeyRound, PackageOpen } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useConfirmPreflight } from '@/api/queries';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import type { Product } from '@/types/domain';

const joined = (items: string[]) => (items.length > 0 ? items.join(', ') : 'none found');

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2 text-xs">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-foreground">{children}</dd>
    </div>
  );
}

/** What was found in the upload. Until the owner confirms it, nothing is built or tested. */
export function PreflightCard({ product }: { product: Product }) {
  const confirm = useConfirmPreflight(product.id);
  const report = product.discovery?.preflight;
  if (!report || product.status !== 'ready') return null;
  const waiting = !report.confirmed;
  const Icon = waiting ? ClipboardCheck : CheckCircle2;

  return (
    <section aria-label="Pre-flight report" className="space-y-3 rounded-xl border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Icon className={waiting ? 'h-4 w-4 text-info' : 'h-4 w-4 text-success'} aria-hidden />
        <h2 className="text-sm font-semibold">Pre-flight report</h2>
        <span className="text-xs text-muted-foreground">{waiting ? 'Check this, then start testing' : 'Confirmed'}</span>
      </div>

      <dl className="space-y-1.5">
        <Row label="Type">{product.productType}</Row>
        <Row label="Languages">{joined(report.languages)}</Row>
        <Row label="Frameworks">{joined(report.frameworks)}</Row>
        <Row label="Starts with">{joined(report.entryPoints)}</Row>
        {report.containerFiles.length > 0 && <Row label="Container files">{joined(report.containerFiles)}</Row>}
        {report.hybrid && (
          <Row label="Hybrid app">
            {report.hybrid.framework}: a web app{report.hybrid.webDir ? ` (built into ${report.hybrid.webDir})` : ''} packed as a mobile app.{' '}
            {report.hybrid.hasAndroid ? 'Android project found.' : 'No Android project found.'}{' '}
            {report.hybrid.hasIos ? 'iOS project found (iOS apps can’t be tested here).' : ''}
          </Row>
        )}
      </dl>

      {report.skippedTotal > 0 && (
        <div className="space-y-1">
          <div className="flex items-center gap-1.5 text-xs font-medium">
            <PackageOpen className="h-3.5 w-3.5 text-muted-foreground" aria-hidden /> Left out of the analysis ({report.skippedTotal})
          </div>
          <ul className="space-y-0.5 text-xs text-muted-foreground">
            {report.skipped.map((s) => (
              <li key={s.path} className="font-mono">
                {s.path} · {s.files} file(s) · {s.megabytes} MB
              </li>
            ))}
          </ul>
        </div>
      )}

      {report.secretFilesTotal > 0 && (
        <div className="space-y-1 rounded-md border border-warning/40 bg-warning/[0.04] p-2.5">
          <div className="flex items-center gap-1.5 text-xs font-medium">
            <KeyRound className="h-3.5 w-3.5 text-warning" aria-hidden /> Files that look like secrets ({report.secretFilesTotal})
          </div>
          <ul className="space-y-0.5 font-mono text-xs text-muted-foreground">
            {report.secretFiles.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
          <p className="text-[11px] text-muted-foreground">Found {report.secretsChecked}. Remove real keys from the upload if you can.</p>
        </div>
      )}

      {confirm.isError && <Notice tone="danger" title={describeError(confirm.error).message} />}
      {waiting && (
        <EditOnly>
          <Button onClick={() => confirm.mutate(undefined)} disabled={confirm.isPending}>
            {confirm.isPending ? 'Starting…' : 'Confirm and start testing'}
          </Button>
        </EditOnly>
      )}
    </section>
  );
}
