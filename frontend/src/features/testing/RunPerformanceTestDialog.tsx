import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select } from '@/components/ui/form';
import type { Product } from '@/types/domain';

/** Mirrors the backend limits (PerformanceOptions). The backend enforces them; this only guides. */
const NORMAL = { users: 20, seconds: 120, rps: 25 };
const MAX_TOTAL_RPS = 100;

const PRESETS = [
  { id: 'light', label: 'Light · 5 users · 30 s', users: 5, seconds: 30 },
  { id: 'normal', label: 'Normal · 10 users · 1 min', users: 10, seconds: 60 },
  { id: 'heavy', label: 'Heavy · 30 users · 2 min', users: 30, seconds: 120 },
  { id: 'peak', label: 'Peak · 50 users · 5 min', users: 50, seconds: 300 },
] as const;

export function RunPerformanceTestDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const [presetId, setPresetId] = useState<(typeof PRESETS)[number]['id']>('normal');
  const [paths, setPaths] = useState('');
  const [p95, setP95] = useState(1000);
  const [approved, setApproved] = useState(false);
  const start = useStartRun(product.id);

  const preset = PRESETS.find((p) => p.id === presetId)!;
  const ratePerUser = 1;
  const totalRps = preset.users * ratePerUser;
  const highLoad = preset.users > NORMAL.users || preset.seconds > NORMAL.seconds || totalRps > NORMAL.rps;
  const pathList = paths
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  const pathError = pathList.some((p) => !p.startsWith('/')) ? 'Use paths like /items' : null;

  const submit = () =>
    start.mutate(
      {
        capability: 'performance',
        options: {
          users: preset.users,
          spawnRate: Math.min(10, Math.max(1, Math.ceil(preset.users / 10))),
          durationSeconds: preset.seconds,
          ratePerUser,
          paths: pathList,
          p95Ms: p95,
        },
        approved: highLoad && approved,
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
      <DialogContent title="Performance test" description={product.target?.url ?? product.sandbox.url ?? ''}>
        <div className="space-y-4">
          <Field label="Load" hint={`About ${totalRps} requests per second · max ${MAX_TOTAL_RPS}`}>
            {(id) => (
              <Select
                id={id}
                value={presetId}
                onChange={(e) => {
                  setPresetId(e.target.value as typeof presetId);
                  setApproved(false);
                }}
              >
                {PRESETS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Pages or endpoints (optional)" hint="Comma separated. Empty: from the API spec, else the home page." error={pathError}>
            {(id) => <Input id={id} value={paths} onChange={(e) => setPaths(e.target.value)} placeholder="/, /products, /api/items" className="font-mono text-xs" />}
          </Field>
          <Field label="Slow if 95% of requests take over">
            {(id) => (
              <Select id={id} value={p95} onChange={(e) => setP95(Number(e.target.value))}>
                {[300, 500, 1000, 2000, 5000].map((ms) => (
                  <option key={ms} value={ms}>
                    {ms >= 1000 ? `${ms / 1000} s` : `${ms} ms`}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {highLoad && (
            <div className="rounded-md border border-warning/40 bg-warning/5 p-3">
              <CheckOption checked={approved} onChange={setApproved} label="I approve high load on this app" />
            </div>
          )}
          <p className="text-xs text-muted-foreground">Read-only requests. Stops early if most requests fail.</p>
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={(highLoad && !approved) || !!pathError || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start test
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
