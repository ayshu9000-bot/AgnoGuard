import { useState } from 'react';
import { Loader2, RotateCcw, Save, Undo2 } from 'lucide-react';
import { useAgentConfig, useAiSettings, useProducts, useSaveAgentConfig } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select } from '@/components/ui/form';
import { formatRelative } from '@/lib/utils';
import type { AgentConfig, AgentSummary } from '@/types/domain';
import { DEFAULT_FORM, isDirty, LIMITS, PROVIDERS, toForm, toInput, validate, type Form } from './config';

/** Admin only: the backend refuses everyone else, so a 403 is shown as the error it is. */
export function AgentConfigForm({ agent }: { agent: AgentSummary }) {
  const products = useProducts();
  const [scope, setScope] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const config = useAgentConfig(agent.id, scope);
  const list = (products.data?.data ?? []).filter((p) => p.status === 'ready');

  return (
    <div className="space-y-4">
      <Field label="Applies to">
        {(id) => (
          <Select
            id={id}
            value={scope ?? ''}
            disabled={dirty}
            title={dirty ? 'Save or cancel first' : undefined}
            onChange={(e) => setScope(e.target.value || null)}
          >
            <option value="">All products</option>
            {list.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        )}
      </Field>

      {config.isPending ? (
        <Skeleton className="h-64 w-full" />
      ) : config.isError ? (
        <ErrorState error={config.error} compact onRetry={() => void config.refetch()} />
      ) : (
        <Editor key={`${agent.id}:${scope}:${config.data.updatedAt}`} agent={agent} scope={scope} saved={config.data} onDirty={setDirty} />
      )}
    </div>
  );
}

function Editor({ agent, scope, saved, onDirty }: { agent: AgentSummary; scope: string | null; saved: AgentConfig; onDirty: (d: boolean) => void }) {
  const [form, setForm] = useState<Form>(() => toForm(saved));
  const save = useSaveAgentConfig(agent.id, scope);
  const ai = useAiSettings();
  const dirty = isDirty(form, saved);
  const errors = validate(form);
  const valid = Object.keys(errors).length === 0;
  const atDefaults = JSON.stringify(form) === JSON.stringify(DEFAULT_FORM);

  const change = (patch: Partial<Form>) => {
    const next = { ...form, ...patch };
    setForm(next);
    onDirty(isDirty(next, saved));
    save.reset();
  };
  const discard = () => {
    setForm(toForm(saved));
    onDirty(false);
    save.reset();
  };

  const systemModel = ai.data?.model;
  const modelHint = form.provider ? 'Blank: the provider’s default model' : systemModel ? `Blank: ${systemModel}` : 'Blank: the system model';

  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (dirty && valid) save.mutate(toInput(form, saved), { onSuccess: () => onDirty(false) });
      }}
    >
      <div className="flex flex-wrap items-center gap-2">
        {dirty ? (
          <Badge tone="warning">Unsaved changes</Badge>
        ) : saved.saved ? (
          <Badge tone="success">Saved{saved.updatedAt ? ` ${formatRelative(saved.updatedAt)}` : ''}</Badge>
        ) : (
          <Badge tone="neutral">Defaults</Badge>
        )}
      </div>

      <CheckOption checked={form.enabled} onChange={(v) => change({ enabled: v })} label="Enabled" />

      <Field label="Provider">
        {(id) => (
          <Select id={id} value={form.provider} onChange={(e) => change({ provider: e.target.value as Form['provider'] })}>
            <option value="">System default</option>
            {PROVIDERS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </Select>
        )}
      </Field>

      <Field label="Model" hint={modelHint} error={errors.model}>
        {(id) => (
          <Input
            id={id}
            value={form.model}
            onChange={(e) => change({ model: e.target.value })}
            maxLength={LIMITS.model.max + 20}
            autoComplete="off"
            spellCheck={false}
            className="font-mono text-xs"
            aria-invalid={!!errors.model}
          />
        )}
      </Field>

      <div className="grid grid-cols-3 gap-3">
        <Field label="Temperature" hint="Blank: agent’s own" error={errors.temperature}>
          {(id) => (
            <Input id={id} type="number" inputMode="decimal" step="0.1" value={form.temperature} onChange={(e) => change({ temperature: e.target.value })} aria-invalid={!!errors.temperature} />
          )}
        </Field>
        <Field label="Max tokens" error={errors.maxTokens}>
          {(id) => <Input id={id} type="number" inputMode="numeric" step="1" value={form.maxTokens} onChange={(e) => change({ maxTokens: e.target.value })} aria-invalid={!!errors.maxTokens} />}
        </Field>
        <Field label="Timeout (s)" error={errors.timeoutS}>
          {(id) => <Input id={id} type="number" inputMode="numeric" step="1" value={form.timeoutS} onChange={(e) => change({ timeoutS: e.target.value })} aria-invalid={!!errors.timeoutS} />}
        </Field>
      </div>

      {save.isError && <Notice tone="danger" title={describeError(save.error).message} />}
      {save.isSuccess && !dirty && <Notice tone="success" title="Saved" />}

      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" disabled={!dirty || !valid || save.isPending}>
          {save.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={!dirty || save.isPending} onClick={discard}>
          <Undo2 /> Cancel
        </Button>
        <Button type="button" variant="ghost" size="sm" className="ml-auto" disabled={atDefaults || save.isPending} onClick={() => change(DEFAULT_FORM)}>
          <RotateCcw /> Defaults
        </Button>
      </div>
    </form>
  );
}
