import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import { useStartRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { CheckOption } from '@/components/ui/form';
import type { Product } from '@/types/domain';

const SCANS = [
  { key: 'secrets', label: 'Secrets', description: 'Keys and passwords in the code' },
  { key: 'code', label: 'Code', description: 'Unsafe patterns' },
  { key: 'dependencies', label: 'Dependencies', description: 'Packages with known flaws' },
  { key: 'config', label: 'Configuration', description: 'Dockerfiles, Kubernetes, Terraform' },
] as const;

type ScanKey = (typeof SCANS)[number]['key'];

export function RunSecurityDialog({ product, open, onOpenChange }: { product: Product; open: boolean; onOpenChange: (o: boolean) => void }) {
  const navigate = useNavigate();
  const [on, setOn] = useState<Record<ScanKey, boolean>>({ secrets: true, code: true, dependencies: true, config: true });
  const [web, setWeb] = useState(false);
  const [pentest, setPentest] = useState(false);
  const [pentestMode, setPentestMode] = useState<'safe' | 'audit'>('safe');
  const [approved, setApproved] = useState(false);
  const start = useStartRun(product.id);
  const target = product.target?.environment === 'production' ? null : (product.target?.url ?? product.sandbox.url ?? null);
  const none = !Object.values(on).some(Boolean) && !(web && target !== null) && !(pentest && target !== null);
  const needsApproval = pentest && target !== null && pentestMode === 'audit';

  const submit = () =>
    start.mutate(
      {
        capability: 'security',
        options: {
          ...on,
          web: web && target !== null,
          pentest: pentest && target !== null,
          pentestMode,
        },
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
      <DialogContent title="Security scan" description={product.name}>
        <div className="space-y-4">
          <div className="space-y-2">
            {SCANS.map((s) => (
              <CheckOption key={s.key} checked={on[s.key]} onChange={(v) => setOn((p) => ({ ...p, [s.key]: v }))} label={s.label} description={s.description} />
            ))}
            <CheckOption
              checked={web && target !== null}
              onChange={setWeb}
              disabled={target === null}
              label="Running app"
              description={target ? 'Passive check of headers and cookies' : 'Needs a sandbox or a non-production Live URL'}
            />
            <CheckOption
              checked={pentest && target !== null}
              onChange={(v) => {
                setPentest(v);
                if (!v) setApproved(false);
              }}
              disabled={target === null}
              label="Pentest"
              description={target ? 'Recon, discovery, headers, CORS, JWT & endpoint checks' : 'Needs a sandbox or a non-production Live URL'}
            />
            {pentest && target !== null && (
              <div className="ml-6 space-y-2 border-l pl-3">
                <CheckOption
                  checked={pentestMode === 'audit'}
                  onChange={(v) => {
                    setPentestMode(v ? 'audit' : 'safe');
                    setApproved(false);
                  }}
                  label="Active audit probes"
                  description="Off: read-only GET checks. On: bounded XSS & SQLi probes."
                />
                {needsApproval && (
                  <CheckOption
                    checked={approved}
                    onChange={setApproved}
                    label="I approve active security probes on this target"
                  />
                )}
              </div>
            )}
          </div>
          <p className="text-xs text-muted-foreground">Code is read, never run. First run downloads the scanners.</p>
          {start.isError && <Notice tone="danger" title={describeError(start.error).message} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button onClick={submit} disabled={none || (needsApproval && !approved) || start.isPending}>
              {start.isPending && <Loader2 className="animate-spin" />}
              Start scan
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
