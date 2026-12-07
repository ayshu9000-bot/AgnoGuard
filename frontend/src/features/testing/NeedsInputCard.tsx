import { useState } from 'react';
import { LockKeyhole } from 'lucide-react';
import { describeError } from '@/api/errors';
import { testRunService } from '@/api/services';
import { useCancelRun, useProductRuns, useProvideRunInput } from '@/api/queries';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/form';
import { useAppToast } from '@/state/toast';
import type { TestRun } from '@/types/domain';

const WALL_SHOT = 'ui-shot-wall.png';

/** Every check of this product that stopped because the app asked for something only the owner has. */
export function WaitingRuns({ productId }: { productId: string }) {
  const runs = useProductRuns(productId);
  const waiting = (runs.data ?? []).filter((r) => r.status === 'needs-input' && r.pause?.need);
  if (waiting.length === 0) return null;
  return (
    <div id="waiting-for-you" className="space-y-4">
      {waiting.map((r) => (
        <NeedsInputCard key={r.id} run={r} />
      ))}
    </div>
  );
}

/**
 * A check stopped at a sign-in, a one-time code or a CAPTCHA. What it had finished is saved; answering
 * here continues it from the same place. What is typed is sent once and never shown again.
 */
export function NeedsInputCard({ run }: { run: TestRun }) {
  const need = run.pause?.need;
  const toast = useAppToast();
  const answer = useProvideRunInput(run);
  const cancel = useCancelRun(run);
  const [values, setValues] = useState<Record<string, string>>({});
  const [save, setSave] = useState(false);
  if (!need) return null;

  const fields = need.fields;
  const complete = fields.every((f) => (values[f.name] ?? '').trim() !== '');
  const shot = run.artifacts.find((a) => a.name === WALL_SHOT);
  const busy = answer.isPending || cancel.isPending;
  const error = answer.isError ? answer.error : cancel.isError ? cancel.error : null;
  const send = (action: 'provide' | 'use-saved' | 'skip') =>
    answer.mutate(
      { action, values: action === 'provide' ? values : undefined, save: action === 'provide' && need.kind === 'login' && save },
      {
        onSuccess: () => {
          setValues({}); // the typed secret does not stay in the page
          toast.success(action === 'skip' ? 'Step skipped — continuing check' : 'Credentials sent — continuing check');
        },
      },
    );

  return (
    <section aria-label="Waiting for your input" className="space-y-3 rounded-xl border border-warning/50 bg-warning/[0.04] p-4">
      <div className="flex flex-wrap items-center gap-2">
        <LockKeyhole className="h-4 w-4 text-warning" aria-hidden />
        <h2 className="text-sm font-semibold">
          This check is waiting for you · {need.label}
        </h2>
      </div>

      <p className="text-sm">{need.reason}</p>
      <p className="text-xs text-muted-foreground">
        Stopped at <span className="font-mono">{need.path}</span> after {need.pagesDone} page{need.pagesDone === 1 ? '' : 's'}
        {need.pagesWaiting > 0 ? `; ${need.pagesWaiting} more waiting` : ''}. What it finished is saved, and it continues from here when you answer.
        {(run.pause?.attempts ?? 0) > 0 ? ` Asked ${run.pause?.attempts} time(s) already.` : ''}
      </p>

      {shot && (
        <img
          src={testRunService.artifactUrl(run.id, shot.name)}
          alt="The page where the check stopped"
          loading="lazy"
          className="max-h-56 rounded border bg-card"
        />
      )}

      <EditOnly>
        {fields.length > 0 ? (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (complete && !busy) send('provide');
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              {fields.map((f) => (
                <Field key={f.name} label={f.label}>
                  {(id) => (
                    <Input
                      id={id}
                      type={f.secret ? 'password' : 'text'}
                      value={values[f.name] ?? ''}
                      onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                      autoComplete="off"
                      spellCheck={false}
                      maxLength={300}
                    />
                  )}
                </Field>
              ))}
            </div>
            {need.kind === 'login' && (
              <label className="flex items-center gap-2 text-xs">
                <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} />
                Keep this as the product’s test login (you can delete it in the product settings)
              </label>
            )}
            <p className="text-[11px] text-muted-foreground">
              Use a test account, not a real person’s. It is sent once, kept encrypted until the check continues, and never written to the report or the audit log.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={!complete || busy}>
                {answer.isPending ? 'Continuing…' : 'Continue the check'}
              </Button>
              {need.kind === 'login' && (
                <Button type="button" variant="outline" onClick={() => send('use-saved')} disabled={busy}>
                  Use the saved test login
                </Button>
              )}
              <Button type="button" variant="outline" onClick={() => send('skip')} disabled={busy}>
                Skip this step
              </Button>
              <Button type="button" variant="ghost" onClick={() => cancel.mutate()} disabled={busy}>
                Stop the check
              </Button>
            </div>
          </form>
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">{need.help ?? 'This cannot be done automatically. Skip this step, or fix it and try again.'}</p>
            <div className="flex flex-wrap gap-2">
              {need.kind !== 'social-login' && need.kind !== 'otp-login' && (
                <Button onClick={() => send('provide')} disabled={busy}>
                  {answer.isPending ? 'Continuing…' : 'Try again'}
                </Button>
              )}
              <Button variant="outline" onClick={() => send('skip')} disabled={busy}>
                Skip this step
              </Button>
              <Button variant="ghost" onClick={() => cancel.mutate()} disabled={busy}>
                Stop the check
              </Button>
            </div>
          </div>
        )}
        {fields.length > 0 && (
          <p className="text-[11px] text-muted-foreground">
            Skipping records this page as not tested (never as passed) and tests the rest as before.
          </p>
        )}
      </EditOnly>

      {error && <Notice tone="danger" title={describeError(error).message} />}
    </section>
  );
}
