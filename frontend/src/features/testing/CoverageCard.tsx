import { CheckCircle2, CircleDashed } from 'lucide-react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { TestRun } from '@/types/domain';

interface Coverage {
  openedText: string;
  levelText: string;
  level: 'full' | 'partial';
  opened: Array<{ path: string; title: string | null; status: number | null }>;
  gaps: Array<{ code: string; text: string }>;
}

const TONE: Record<string, BadgeTone> = { passed: 'success', failed: 'danger', inconclusive: 'warning', partial: 'warning' };

/** What a finished UI run really covered: the screens it opened, what it did not test and why, and one outcome. */
export function CoverageCard({ run }: { run: TestRun }) {
  const cov = run.summary?.coverage as Coverage | undefined;
  const outcome = typeof run.summary?.outcome === 'string' ? run.summary.outcome : null;
  if (!cov || run.status !== 'completed') return null;
  const label = typeof run.summary?.outcomeLabel === 'string' ? run.summary.outcomeLabel : null;
  return (
    <section aria-label="What was tested" className={cn('space-y-2 rounded-lg border p-3', cov.level === 'partial' ? 'border-warning/50' : 'border-success/40')}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">What was tested</h2>
        {label && outcome && <Badge tone={TONE[outcome] ?? 'neutral'}>{label}</Badge>}
        <span className="text-xs text-muted-foreground">{cov.levelText}</span>
      </div>
      <p className="flex items-start gap-1.5 text-sm">
        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden />
        <span>{cov.openedText}</span>
      </p>
      {cov.gaps.length > 0 && (
        <div className="space-y-1">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Not tested</h3>
          <ul className="space-y-1">
            {cov.gaps.map((g) => (
              <li key={g.code} className="flex items-start gap-1.5 text-sm">
                <CircleDashed className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
                <span>{g.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
