import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useAiSettings, useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select, Textarea } from '@/components/ui/form';
import type { Product } from '@/types/domain';

/** Mirrors the backend limits (UiTestOptions). The backend enforces them; this only guides. */
const PAGE_LIMITS = [5, 15, 30, 50];
const MAX_GOALS = 5;

export function RunUiTestDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const ai = useAiSettings();
  const hasAi = ai.data?.configured ?? false;
  const [maxPages, setMaxPages] = useState(15);
  const [startPath, setStartPath] = useState('/');
  const [journeys, setJourneys] = useState(true);
  const [goals, setGoals] = useState('');
  const [allowSubmit, setAllowSubmit] = useState(false);
  const [approved, setApproved] = useState(false);
  const start = useStartRun(product.id);

  const pathError = !startPath.startsWith('/') || startPath.startsWith('//') ? 'Use a path like /shop' : null;
  const goalList = goals
    .split('\n')
    .map((g) => g.trim())
    .filter(Boolean);
  const goalError = goalList.length > MAX_GOALS ? `At most ${MAX_GOALS}` : goalList.some((g) => g.length > 200) ? 'Keep each under 200 characters' : null;
  const useJourneys = journeys && hasAi;
  const needsApproval = useJourneys && allowSubmit;

  const submit = () =>
    start.mutate(
      {
        capability: 'ui',
        options: { maxPages, startPath, journeys: useJourneys, goals: useJourneys ? goalList : [], allowFormSubmit: needsApproval },
        approved: needsApproval && approved,
      },
      {
        onSuccess: (run) => {
          onOpenChange(false);
          navigate(`/runs/${run.id}`);
        },
      },
    );

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) start.reset();
        onOpenChange(o);
      }}
    >
      <DialogContent title="UI test" description={product.target?.url ?? product.sandbox.url ?? ''}>
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Pages">
              {(id) => (
                <Select id={id} value={maxPages} onChange={(e) => setMaxPages(Number(e.target.value))}>
                  {PAGE_LIMITS.map((n) => (
                    <option key={n} value={n}>
                      Up to {n}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Start at" error={pathError}>
              {(id) => <Input id={id} value={startPath} onChange={(e) => setStartPath(e.target.value)} className="font-mono text-xs" />}
            </Field>
          </div>

          <CheckOption
            checked={useJourneys}
            onChange={setJourneys}
            disabled={!hasAi}
            label="AI journeys"
            description={hasAi ? 'The AI uses the app like a visitor.' : 'Needs the AI key in backend/.env.'}
          />
          {useJourneys && (
            <>
              <Field label="Journeys (optional)" hint="One per line. Empty: the AI picks." error={goalError}>
                {(id) => (
                  <Textarea id={id} rows={3} value={goals} onChange={(e) => setGoals(e.target.value)} placeholder={'Search for a product\nAdd it to the cart'} />
                )}
              </Field>
              <CheckOption
                checked={allowSubmit}
                onChange={(v) => {
                  setAllowSubmit(v);
                  setApproved(false);
                }}
                label="Allow form submits"
                description="Off: forms are filled, never sent."
              />
              {allowSubmit && (
                <div className="rounded-md border border-warning/40 bg-warning/5 p-3">
                  <CheckOption checked={approved} onChange={setApproved} label="I approve sending forms to this app" />
                </div>
              )}
            </>
          )}

          <p className="text-xs text-muted-foreground">Never logs out or deletes. Stays on this site.</p>
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={!!pathError || !!goalError || (needsApproval && !approved) || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start test
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
