import { RotateCw } from 'lucide-react';
import { useRunCheck } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';

/** What was checked on this computer before anything starts, and every problem with its fix. */
export function RunCheckCard({ productId }: { productId: string }) {
  const q = useRunCheck(productId);
  if (q.isError) return <Notice tone="danger" title={`Couldn't check this computer: ${describeError(q.error).message}`} />;
  if (!q.data) return null;
  const { ok, target, checks } = q.data;
  const problems = checks.filter((c) => !c.ok);
  const title = ok
    ? `This computer is ready to ${target === 'android' ? 'run the Android test' : 'build the app'}`
    : target === 'android'
      ? "The Android emulator can't run on this computer yet, so the app is not tested"
      : "The app can't be built on this computer yet";

  return (
    <Notice
      tone={!ok ? 'danger' : problems.length ? 'warning' : 'info'}
      title={title}
      action={
        <Button size="sm" variant="ghost" onClick={() => void q.refetch()} disabled={q.isFetching}>
          <RotateCw className="h-3.5 w-3.5" />
          Check again
        </Button>
      }
    >
      {problems.length > 0 && (
        <ul className="space-y-1 text-xs">
          {problems.map((c) => (
            <li key={c.id}>
              <span className="font-medium text-foreground">{c.name}:</span> {c.detail}.{c.fix && c.fix !== c.detail ? ` ${c.fix}` : ''}
            </li>
          ))}
        </ul>
      )}
      <details className="mt-1 text-xs">
        <summary className="cursor-pointer">Everything checked ({checks.length})</summary>
        <ul className="mt-1 space-y-0.5">
          {checks.map((c) => (
            <li key={c.id}>
              {c.ok ? 'OK' : 'Problem'} · {c.name}: {c.detail}
            </li>
          ))}
        </ul>
      </details>
    </Notice>
  );
}
