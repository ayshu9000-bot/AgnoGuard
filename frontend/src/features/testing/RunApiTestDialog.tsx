import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Field, Select, Textarea } from '@/components/ui/form';
import type { Product } from '@/types/domain';

const DEPTHS = [
  { value: 30, label: 'Quick · 30 s' },
  { value: 120, label: 'Standard · 2 min' },
  { value: 300, label: 'Deep · 5 min' },
];

export function RunApiTestDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const [maxSeconds, setMaxSeconds] = useState(120);
  const [stateChanging, setStateChanging] = useState(false);
  const [approved, setApproved] = useState(false);
  const [exclude, setExclude] = useState('');
  const [follow, setFollow] = useState(true);
  const [securityAudit, setSecurityAudit] = useState(true);
  const start = useStartRun(product.id);

  const excludePaths = exclude
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  const blocked = stateChanging && !approved;

  const submit = () =>
    start.mutate(
      {
        capability: 'api',
        options: { maxSeconds, allowStateChanging: stateChanging, excludePaths, chainCalls: follow, securityAudit },
        approved: stateChanging && approved,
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
      <DialogContent title="API test" description={product.target?.url ?? product.sandbox.url ?? ''}>
        <div className="space-y-4">
          <Field label="Depth">
            {(id) => (
              <Select id={id} value={maxSeconds} onChange={(e) => setMaxSeconds(Number(e.target.value))}>
                {DEPTHS.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Skip paths" hint="One regex per line, e.g. ^/admin">
            {(id) => <Textarea id={id} rows={2} value={exclude} onChange={(e) => setExclude(e.target.value)} className="font-mono text-xs" />}
          </Field>
          <CheckOption checked={follow} onChange={setFollow} label="Follow links" />
          <CheckOption checked={securityAudit} onChange={setSecurityAudit} label="Contract security audit" description="Checks auth, IDOR boundaries and error leakage" />
          <CheckOption
            checked={stateChanging}
            onChange={(v) => {
              setStateChanging(v);
              if (!v) setApproved(false);
            }}
            label="Include POST, PUT, PATCH, DELETE"
          />
          {stateChanging && (
            <div className="rounded-md border border-warning/40 bg-warning/5 p-3">
              <CheckOption checked={approved} onChange={setApproved} label="I approve requests that may change data on this target" />
            </div>
          )}
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={blocked || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start test
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
