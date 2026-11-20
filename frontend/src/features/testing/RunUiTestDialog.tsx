import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { Field, Input, Select } from '@/components/ui/form';
import type { Product } from '@/types/domain';

/** Mirrors the backend limits (UiTestOptions). The backend enforces them; this only guides. */
const PAGE_LIMITS = [5, 15, 30, 50];

export function RunUiTestDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const [maxPages, setMaxPages] = useState(15);
  const [startPath, setStartPath] = useState('/');
  const start = useStartRun(product.id);
  const pathError = !startPath.startsWith('/') || startPath.startsWith('//') ? 'Use a path like /shop' : null;

  const submit = () =>
    start.mutate(
      { capability: 'ui', options: { maxPages, startPath }, approved: false },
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
          <p className="text-xs text-muted-foreground">Opens pages and follows links. Never submits forms.</p>
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={!!pathError || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start test
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
