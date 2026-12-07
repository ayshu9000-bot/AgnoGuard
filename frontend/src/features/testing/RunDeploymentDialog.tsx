import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { Field, Input } from '@/components/ui/form';
import type { Product } from '@/types/domain';

export function RunDeploymentDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const [path, setPath] = useState('');
  const start = useStartRun(product.id);
  const error = path && !path.startsWith('/') ? 'Use a path like /health' : null;

  const submit = () =>
    start.mutate(
      { capability: 'deployment', options: path ? { healthPaths: [path.trim()] } : {}, approved: false },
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
      <DialogContent title="Deployment check" description={product.target?.url ?? product.sandbox.url ?? 'Static readiness check (no running app needed)'}>
        <div className="space-y-4">
          <Field label="Health path (optional)" hint="Used if a Sandbox or Live URL is active. Empty: tries /health, /healthz, /ready and more." error={error}>
            {(id) => <Input id={id} value={path} onChange={(e) => setPath(e.target.value)} placeholder="/health" className="font-mono text-xs" />}
          </Field>
          <p className="text-xs text-muted-foreground">Does not start the app. Checks Dockerfile, dependencies, CI, docs (and mobile signing), plus read-only health probes if already running.</p>
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={!!error || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start check
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
