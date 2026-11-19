import type { ReactNode } from 'react';
import { CheckCircle2, CircleAlert, FileCog, Loader2 } from 'lucide-react';
import { useAiSettings, useAppConfig, useTestAiKey } from '@/api/queries';
import { describeError } from '@/api/errors';
import { PageHeader } from '@/components/layout/PageHeader';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import type { AiSettings, AppConfig } from '@/types/domain';
import { cn } from '@/lib/utils';

/** Read-only: everything is set in backend/.env, then the backend is restarted. */
export function SettingsPage() {
  const ai = useAiSettings();
  const config = useAppConfig();
  return (
    <div className="mx-auto max-w-2xl space-y-6 p-6">
      <PageHeader title="Settings" />
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <FileCog className="h-4 w-4 shrink-0" aria-hidden />
        <span>
          Edit <code className="rounded bg-muted px-1 font-mono text-xs">backend/.env</code>, then restart AgnoGuard.
        </span>
      </p>
      {ai.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : ai.isError ? (
        <ErrorState error={ai.error} onRetry={() => void ai.refetch()} />
      ) : (
        <AiModelCard settings={ai.data} />
      )}
      {config.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : config.isError ? (
        <ErrorState error={config.error} onRetry={() => void config.refetch()} />
      ) : (
        <LimitsCard config={config.data} />
      )}
    </div>
  );
}

function AiModelCard({ settings }: { settings: AiSettings }) {
  const test = useTestAiKey();
  const provider = settings.provider === 'anthropic' ? 'Anthropic' : 'OpenRouter';
  const status = !settings.configured
    ? { icon: CircleAlert, text: 'Not set', className: 'text-muted-foreground' }
    : settings.verified
      ? { icon: CheckCircle2, text: 'Working', className: 'text-success' }
      : { icon: CircleAlert, text: 'Not tested', className: 'text-warning' };
  const StatusIcon = status.icon;

  return (
    <Card>
      <CardHeader
        title="AI model"
        actions={
          <span className={cn('inline-flex items-center gap-1.5 text-xs font-medium', status.className)}>
            <StatusIcon className="h-3.5 w-3.5" aria-hidden /> {status.text}
          </span>
        }
      />
      <div className="space-y-4 p-4">
        <dl className="divide-y text-sm">
          <Row label="Provider" value={provider} env="AGNOGUARD_AI_PROVIDER" />
          <Row label="Model" value={<span className="font-mono text-xs">{settings.model}</span>} env="AGNOGUARD_AI_MODEL" />
          <Row label="API key" value={settings.keyHint ? <span className="font-mono text-xs">{settings.keyHint}</span> : 'Not set'} env="AGNOGUARD_AI_API_KEY" />
        </dl>
        {test.data && <Notice tone={test.data.ok ? 'success' : 'danger'} title={test.data.message} />}
        {test.isError && <Notice tone="danger" title={describeError(test.error).message} />}
        {settings.configured && (
          <Button variant="outline" size="sm" onClick={() => test.mutate(undefined)} disabled={test.isPending}>
            {test.isPending && <Loader2 className="animate-spin" />}
            Test key
          </Button>
        )}
      </div>
    </Card>
  );
}

function LimitsCard({ config: c }: { config: AppConfig }) {
  const onOff = (v: boolean) => (v ? 'On' : 'Off');
  return (
    <Card>
      <CardHeader title="Limits and defaults" />
      <dl className="divide-y px-4 text-sm">
        <Row label="Max upload" value={`${c.maxUploadMb} MB`} env="AGNOGUARD_MAX_UPLOAD_MB" />
        <Row label="Max unzipped size" value={`${c.maxExtractedMb} MB`} env="AGNOGUARD_MAX_EXTRACTED_MB" />
        <Row label="Max files" value={c.maxFiles.toLocaleString()} env="AGNOGUARD_MAX_FILES" />
        <Row label="GitHub token" value={c.githubTokenSet ? 'Set · private repos on' : 'Not set · public repos only'} env="AGNOGUARD_GITHUB_TOKEN" />
        <Row label="Sandbox memory / CPU" value={`${c.sandboxMemory} · ${c.sandboxCpus} CPU`} env="AGNOGUARD_SANDBOX_MEMORY / _CPUS" />
        <Row label="Sandbox stops after" value={`${c.sandboxTtlMinutes} min`} env="AGNOGUARD_SANDBOX_TTL_MINUTES" />
        <Row label="Build time limit" value={`${Math.round(c.sandboxBuildTimeoutS / 60)} min`} env="AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S" />
        <Row label="Start sandbox automatically" value={onOff(c.sandboxAutostart)} env="AGNOGUARD_SANDBOX_AUTOSTART" />
        <Row label="Run checks automatically" value={onOff(c.autoRunChecks)} env="AGNOGUARD_AUTO_RUN_CHECKS" />
        <Row label="Auto API test" value={`${c.autoApiSeconds} s`} env="AGNOGUARD_AUTO_API_SECONDS" />
        <Row label="Auto performance test" value={`${c.autoPerfUsers} users · ${c.autoPerfSeconds} s`} env="AGNOGUARD_AUTO_PERF_USERS / _SECONDS" />
      </dl>
    </Card>
  );
}

function Row({ label, value, env }: { label: string; value: ReactNode; env: string }) {
  return (
    <div className="flex items-center justify-between gap-4 py-2.5">
      <dt>
        <div>{label}</div>
        <div className="font-mono text-[11px] text-muted-foreground">{env}</div>
      </dt>
      <dd className="text-right">{value}</dd>
    </div>
  );
}
