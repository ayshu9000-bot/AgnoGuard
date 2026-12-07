import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileArchive, Github, Loader2, Upload } from 'lucide-react';
import { useAppConfig, useRegisterGithub, useRegisterZip } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { Field, Input, Select } from '@/components/ui/form';
import { SegmentedControl } from '@/components/ui/segmented-control';
import type { RiskTier, TargetEnvironment } from '@/types/domain';
import { cn } from '@/lib/utils';
import { AssessmentKindPicker, EMAIL_PATTERN, KIND_CHECKS, type AssessmentKind } from './ChecksPicker';
import { ENVIRONMENT_LABELS, RISK_LABELS } from './ProductBadges';

const DEFAULT_MAX_MB = 200; // until the backend config has loaded; the backend enforces the real limit
/** Loose check only; the backend parses every common link form (no https, www., .git, /tree/branch/folder, git@…). */
const GITHUB_URL = /^(?:https?:\/\/)?(?:www\.)?github\.com[/:][A-Za-z0-9-]+\/[A-Za-z0-9._-]+/i;
const GIT_SSH = /^git@github\.com:[A-Za-z0-9-]+\/[A-Za-z0-9._-]+/i;
const STEPS = ['Source', 'Type', 'Owner'] as const;

export function AddProductDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const navigate = useNavigate();
  const [step, setStep] = useState(0);
  const [source, setSource] = useState<'github' | 'zip'>('github');
  const [name, setName] = useState('');
  const [url, setUrl] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<AssessmentKind>('testing');
  const [ownerEmail, setOwnerEmail] = useState('');
  const [environment, setEnvironment] = useState<TargetEnvironment>('development');
  const [riskTier, setRiskTier] = useState<RiskTier>('tier_3');
  const [touched, setTouched] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const appConfig = useAppConfig().data;
  const MAX_MB = appConfig?.maxUploadMb ?? DEFAULT_MAX_MB;
  // The accepted file types come from the backend (AGNOGUARD_UPLOAD_FORMATS); until they load the server decides.
  const formats = appConfig?.uploadFormats ?? [];
  const formatList = formats.map((f) => `.${f}`).join(', ');
  const zip = useRegisterZip();
  const github = useRegisterGithub();
  const mutation = source === 'zip' ? zip : github;

  const errors = {
    url: source === 'github' && !(GITHUB_URL.test(url.trim()) || GIT_SSH.test(url.trim())) ? 'Paste a GitHub link, e.g. github.com/owner/repo' : null,
    file:
      source === 'zip'
        ? !file
          ? `Choose a file${formatList ? `: ${formatList}` : ''}`
          : formats.length > 0 && !formats.some((f) => file.name.toLowerCase().endsWith(`.${f}`))
            ? `Must be one of: ${formatList}`
            : file.size > MAX_MB * 1024 * 1024
              ? `Max ${MAX_MB} MB`
              : null
        : null,
    name: source === 'zip' && !name.trim() ? 'Enter a name' : null,
    email: !EMAIL_PATTERN.test(ownerEmail.trim()) ? 'Enter a valid email' : null,
  };
  const stepErrors = [[errors.url, errors.file, errors.name], [], [errors.email]];
  const stepInvalid = stepErrors[step].some(Boolean);

  const reset = () => {
    setStep(0);
    setName('');
    setUrl('');
    setFile(null);
    setKind('testing');
    setOwnerEmail('');
    setTouched(false);
    zip.reset();
    github.reset();
  };

  const close = (next: boolean) => {
    if (!next && mutation.isPending) return;
    if (!next) reset();
    onOpenChange(next);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (stepInvalid) return;
    if (step < STEPS.length - 1) {
      setStep(step + 1);
      setTouched(false);
      return;
    }
    const done = (product: { id: string } | void) => {
      reset();
      onOpenChange(false);
      if (product) navigate(`/products/${product.id}?ask=1`);
    };
    const assessment = { checks: KIND_CHECKS[kind], ownerEmail: ownerEmail.trim() };
    if (source === 'zip' && file) {
      zip.mutate({ file, name: name.trim(), environment, riskTier, ...assessment }, { onSuccess: done });
    } else {
      github.mutate({ repositoryUrl: url.trim(), name: name.trim() || undefined, environment, riskTier, ...assessment }, { onSuccess: done });
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent title="Add product" description="Source is analysed, never run on this machine.">
        <form onSubmit={submit} className="space-y-4" noValidate>
          <ol className="flex items-center gap-2 text-xs" aria-label="Steps">
            {STEPS.map((label, i) => (
              <li key={label} className="flex items-center gap-2" aria-current={i === step ? 'step' : undefined}>
                <span
                  className={cn(
                    'flex h-5 w-5 items-center justify-center rounded-full border text-[11px] tabular-nums',
                    i < step && 'border-primary bg-primary text-primary-foreground',
                    i === step && 'border-primary text-primary',
                    i > step && 'text-muted-foreground',
                  )}
                >
                  {i + 1}
                </span>
                <span className={i === step ? 'font-medium' : 'text-muted-foreground'}>{label}</span>
                {i < STEPS.length - 1 && <span className="h-px w-6 bg-border" aria-hidden />}
              </li>
            ))}
          </ol>

          {step === 0 && (
            <>
              <SegmentedControl
                ariaLabel="Source"
                value={source}
                onChange={(v) => {
                  setSource(v);
                  setTouched(false);
                }}
                options={[
                  { value: 'github', label: 'GitHub', icon: Github },
                  { value: 'zip', label: 'ZIP file', icon: FileArchive },
                ]}
              />

              {source === 'github' ? (
                <Field
                  label="Repository URL"
                  hint="Link a branch or folder to use just that."
                  error={touched ? errors.url : null}
                >
                  {(id) => (
                    <Input
                      id={id}
                      value={url}
                      onChange={(e) => setUrl(e.target.value)}
                      placeholder="github.com/owner/repo"
                      autoFocus
                      aria-invalid={touched && !!errors.url}
                    />
                  )}
                </Field>
              ) : (
                <Field label="Package / ZIP file" error={touched ? errors.file : null}>
                  {(id) => (
                    <>
                      <input
                        id={id}
                        ref={fileInput}
                        type="file"
                        accept={formats.length > 0 ? formatList.replace(/ /g, '') : undefined}
                        className="sr-only"
                        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                      />
                      <button
                        type="button"
                        onClick={() => fileInput.current?.click()}
                        className={cn(
                          'flex w-full items-center gap-3 rounded-md border border-dashed px-3 py-4 text-left text-sm hover:bg-muted/50',
                          touched && errors.file && 'border-danger',
                        )}
                      >
                        <Upload className="h-4 w-4 text-muted-foreground" aria-hidden />
                        {file ? (
                          <span className="min-w-0 truncate">
                            {file.name} <span className="text-muted-foreground">· {(file.size / 1024 / 1024).toFixed(1)} MB</span>
                          </span>
                        ) : (
                          <span className="text-muted-foreground">Choose {formatList || 'a file'} (max {MAX_MB} MB)</span>
                        )}
                      </button>
                    </>
                  )}
                </Field>
              )}

              <Field label={source === 'github' ? 'Name (optional)' : 'Name'} error={touched ? errors.name : null}>
                {(id) => <Input id={id} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />}
              </Field>

              <div className="rounded-xl border border-border bg-muted/30 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-foreground">Before you upload — ensure your project has:</div>
                <ul className="list-disc space-y-1 pl-4 text-muted-foreground">
                  <li>
                    <strong className="text-foreground">Dockerfile (Full-Stack):</strong> Include a root <code className="font-mono">Dockerfile</code> if your repo has both frontend and backend so both start in the sandbox.
                  </li>
                  <li>
                    <strong className="text-foreground">Environment Keys:</strong> Include <code className="font-mono">.env.example</code> (or env references) so AgnoGuard auto-detects required API keys.
                  </li>
                  <li>
                    <strong className="text-foreground">Backend APIs:</strong> Include <code className="font-mono">openapi.json</code>/<code className="font-mono">yaml</code> (or add a Live URL after upload).
                  </li>
                  <li>
                    <strong className="text-foreground">Mobile Apps:</strong> Upload <code className="font-mono">.apk</code> for Android UI testing (<code className="font-mono">.aab</code> / <code className="font-mono">.ipa</code> support security &amp; release checks).
                  </li>
                </ul>
              </div>
            </>
          )}

          {step === 1 && <AssessmentKindPicker value={kind} onChange={setKind} />}

          {step === 2 && (
            <>
              <Field label="Owner email" hint="The report is sent here." error={touched ? errors.email : null}>
                {(id) => (
                  <Input
                    id={id}
                    type="email"
                    autoComplete="email"
                    value={ownerEmail}
                    onChange={(e) => setOwnerEmail(e.target.value)}
                    placeholder="name@company.com"
                    autoFocus
                    aria-invalid={touched && !!errors.email}
                  />
                )}
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Environment">
                  {(id) => (
                    <Select id={id} value={environment} onChange={(e) => setEnvironment(e.target.value as TargetEnvironment)}>
                      {Object.entries(ENVIRONMENT_LABELS).map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Risk">
                  {(id) => (
                    <Select id={id} value={riskTier} onChange={(e) => setRiskTier(e.target.value as RiskTier)}>
                      {Object.entries(RISK_LABELS).map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
            </>
          )}

          {mutation.isError && <Notice tone="danger" title={describeError(mutation.error).message} />}

          <div className="flex justify-between gap-2">
            {step > 0 ? (
              <Button variant="ghost" onClick={() => setStep(step - 1)} disabled={mutation.isPending}>
                Back
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => close(false)} disabled={mutation.isPending}>
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending}>
                {mutation.isPending && <Loader2 className="animate-spin" />}
                {step < STEPS.length - 1 ? 'Next' : 'Add product'}
              </Button>
            </div>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
