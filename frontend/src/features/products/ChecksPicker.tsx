import { FlaskConical, Rocket, ShieldCheck, type LucideIcon } from 'lucide-react';
import type { CheckKey } from '@/types/domain';
import { cn } from '@/lib/utils';

/** What the user picks. Each type maps to the checks the backend runs and reports on. */
export type AssessmentKind = 'testing' | 'security' | 'deployment';

export const KIND_CHECKS: Record<AssessmentKind, CheckKey[]> = {
  testing: ['ui', 'api', 'performance'],
  security: ['security'],
  deployment: ['deployment'],
};

export const KINDS: Array<{ kind: AssessmentKind; label: string; hint: string; icon: LucideIcon }> = [
  { kind: 'testing', label: 'Testing', hint: 'UI, API and performance (needs running app / emulator)', icon: FlaskConical },
  { kind: 'security', label: 'Security testing', hint: 'Code, secrets and dependencies (no running app needed)', icon: ShieldCheck },
  { kind: 'deployment', label: 'Deployment', hint: 'Dockerfile, config, CI & health (no running app needed)', icon: Rocket },
];

export const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** Best match for an existing assessment's checks (used to pre-select "New assessment"). */
export function kindFromChecks(checks: CheckKey[]): AssessmentKind {
  const set = new Set(checks);
  const match = (Object.keys(KIND_CHECKS) as AssessmentKind[]).find(
    (k) => KIND_CHECKS[k].length === set.size && KIND_CHECKS[k].every((c) => set.has(c)),
  );
  return match ?? 'testing';
}

export function AssessmentKindPicker({ value, onChange }: { value: AssessmentKind; onChange: (kind: AssessmentKind) => void }) {
  return (
    <div role="radiogroup" aria-label="Assessment type" className="grid grid-cols-3 gap-2">
      {KINDS.map(({ kind, label, hint, icon: Icon }) => {
        const selected = value === kind;
        return (
          <button
            key={kind}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(kind)}
            className={cn(
              'flex flex-col items-start gap-1.5 rounded-md border p-3 text-left transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30',
              selected && 'border-primary bg-primary/5 ring-1 ring-primary/30',
            )}
          >
            <Icon className={cn('h-4 w-4', selected ? 'text-primary' : 'text-muted-foreground')} aria-hidden />
            <span className="text-sm font-medium">{label}</span>
            <span className="text-xs text-muted-foreground">{hint}</span>
          </button>
        );
      })}
    </div>
  );
}
