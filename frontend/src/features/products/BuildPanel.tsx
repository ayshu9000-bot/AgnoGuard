import { useEffect, useRef, useState } from 'react';
import { Check, Circle, Loader2, X } from 'lucide-react';
import { useSandboxActivity } from '@/api/queries';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { Card, CardHeader } from '@/components/ui/card';
import { useNow } from '@/lib/hooks';
import { cn, durationBetween } from '@/lib/utils';
import type { Product, SandboxActivity } from '@/types/domain';

const TONE: Record<string, { label: string; tone: BadgeTone }> = {
  building: { label: 'Building', tone: 'info' },
  starting: { label: 'Starting', tone: 'info' },
  running: { label: 'Running', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
};

const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour12: false });

/**
 * What the backend is doing while the app builds: the steps as they happen, and the build output
 * as it is written. Shown while building or starting, and after a failure.
 */
export function BuildPanel({ product }: { product: Product }) {
  const status = product.sandbox.status;
  const active = status === 'building' || status === 'starting';
  const show = active || status === 'failed';
  const [showAll, setShowAll] = useState(false);
  const activity = useSandboxActivity(product.id, active, showAll);
  const now = useNow(1000, active);
  const pane = useRef<HTMLPreElement>(null);
  const [follow, setFollow] = useState(true);
  const data = activity.data;
  const progress = data?.progress ?? null;
  const hiddenCount = Object.values(data?.hidden ?? {}).reduce((a, b) => a + b, 0);

  useEffect(() => {
    if (follow && pane.current) pane.current.scrollTop = pane.current.scrollHeight;
  }, [data?.log, follow]);

  if (!show) return null;
  const steps = data?.steps ?? [];
  const current = data?.status ?? status;
  const meta = TONE[current] ?? TONE.building;
  const failed = current === 'failed';

  return (
    <Card>
      <CardHeader
        title="Build"
        actions={
          <div className="flex items-center gap-2">
            {steps[0] && (
              <span className="font-mono text-xs tabular-nums text-muted-foreground">
                {durationBetween(steps[0].at, active ? null : steps[steps.length - 1].at, now)}
              </span>
            )}
            <Badge tone={meta.tone}>
              {active && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
              {meta.label}
            </Badge>
          </div>
        }
      />
      <div className="space-y-3 p-4">
        {progress && <ProgressLine progress={progress} active={active} />}
        {steps.length > 0 && (
          <ol className="space-y-1.5" aria-label="Steps">
            {steps.map((s, i) => {
              const last = i === steps.length - 1;
              const Icon = last && active ? Loader2 : last && failed ? X : Check;
              return (
                <li key={`${s.at}-${i}`} className="flex items-center gap-2 text-sm">
                  <Icon
                    className={cn('h-3.5 w-3.5 shrink-0', last && active ? 'animate-spin text-primary' : last && failed ? 'text-danger' : 'text-success')}
                    aria-hidden
                  />
                  <span className={cn('min-w-0 flex-1 truncate', last ? 'font-medium' : 'text-muted-foreground')}>{s.text}</span>
                  <span className="font-mono text-[11px] tabular-nums text-muted-foreground">{time(s.at)}</span>
                </li>
              );
            })}
            {active && (
              <li className="flex items-center gap-2 text-sm text-muted-foreground/60">
                <Circle className="h-3.5 w-3.5 shrink-0" aria-hidden /> …
              </li>
            )}
          </ol>
        )}

        <div className="overflow-hidden rounded-md border bg-muted/30">
          <div className="flex items-center justify-between border-b px-3 py-1.5">
            <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">Output</span>
            <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
              {(hiddenCount > 0 || showAll) && (
                <button type="button" className="hover:text-foreground hover:underline" onClick={() => setShowAll((v) => !v)}>
                  {showAll
                    ? 'Fold progress and warnings'
                    : `Show everything (${Object.entries(data?.hidden ?? {}).map(([k, n]) => `${n} ${k}`).join(', ')} folded)`}
                </button>
              )}
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow
              </label>
            </div>
          </div>
          {/* Build and app output is shown as plain text only. */}
          <pre
            ref={pane}
            className="max-h-[420px] min-h-[160px] overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-[11px] leading-relaxed"
            onScroll={(e) => {
              const el = e.currentTarget;
              setFollow(el.scrollHeight - el.scrollTop - el.clientHeight < 24);
            }}
          >
            {data ? data.log || 'Waiting for output…' : 'Connecting…'}
          </pre>
        </div>
      </div>
    </Card>
  );
}

const minutes = (seconds: number) => {
  const m = Math.floor(seconds / 60);
  return m > 0 ? `${m} min ${seconds % 60} s` : `${seconds} s`;
};

/** The build in one line: step "n of N" in words, time used against the limit, and a warning when it goes quiet. */
function ProgressLine({ progress, active }: { progress: NonNullable<SandboxActivity['progress']>; active: boolean }) {
  const { step, elapsedSeconds, limitSeconds, quietSeconds } = progress;
  const nearLimit = active && elapsedSeconds > limitSeconds * 0.8;
  return (
    <div className="space-y-1 rounded-md border bg-muted/30 px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium text-foreground">
          {step ? `Step ${step.index} of ${step.total}: ${step.label ?? step.title}` : 'Preparing the build'}
        </span>
        <span className={cn('font-mono tabular-nums', nearLimit ? 'text-warning' : 'text-muted-foreground')}>
          {minutes(elapsedSeconds)} of {minutes(limitSeconds)} limit
        </span>
      </div>
      {active && quietSeconds !== null && quietSeconds >= 30 && (
        <div className="text-muted-foreground">No new output for {minutes(quietSeconds)}: this step is still working. Large installs and file steps can be slow.</div>
      )}
      {nearLimit && <div className="text-warning">Close to the build time limit. It can be raised with AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S in backend/.env.</div>}
    </div>
  );
}
