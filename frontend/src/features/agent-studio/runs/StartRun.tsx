import { useMemo, useRef, useState } from 'react';
import { Loader2, Play } from 'lucide-react';
import { useAgentInfo, useAgents, useProducts, useStartAgentRun } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { Notice, Skeleton } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select } from '@/components/ui/form';
import { useWorkspaceStore } from '@/state/workspace';
import { choices, fieldErrors, fieldsOf, initialValues, newKey, toParams, validate, type Schema, type Values } from './runs';

/** Pick an available agent, fill in its input, start it. Viewers don't see this (the backend refuses them too). */
export function StartRun({ onStarted }: { onStarted: (runId: string) => void }) {
  const agents = useAgents();
  const products = useProducts();
  const contextProduct = useWorkspaceStore((s) => s.selectedProductId);
  const list = useMemo(() => choices(agents.data?.data ?? []), [agents.data]);
  const [picked, setPicked] = useState<string>('');
  const agentId = list.find((c) => c.id === picked && c.executable)?.id ?? list.find((c) => c.executable)?.id ?? '';
  const info = useAgentInfo(agentId || null);
  const fields = useMemo(() => fieldsOf((info.data?.inputSchema ?? null) as Schema), [info.data]);
  const [values, setValues] = useState<Values>({});
  const [forAgent, setForAgent] = useState('');
  const [productId, setProductId] = useState<string>('');
  const [touched, setTouched] = useState(false);
  const key = useRef(newKey());
  const start = useStartAgentRun(agentId);

  // Start each agent's form from its own defaults.
  if (info.data && forAgent !== info.data.id) {
    setForAgent(info.data.id);
    setValues(initialValues(fields));
    setTouched(false);
    key.current = newKey();
  }

  const scope = productId || contextProduct || '';
  const errors = { ...(touched ? validate(fields, values) : {}), ...fieldErrors(start.error) };
  const unsupported = fields.some((f) => f.kind === 'unsupported' && f.required);
  const ready = info.data?.runnable === true && !unsupported;
  const change = (name: string, v: string | boolean) => {
    setValues((cur) => ({ ...cur, [name]: v }));
    key.current = newKey(); // changed input is a new request
    start.reset();
  };

  const submit = () => {
    setTouched(true);
    if (!ready || Object.keys(validate(fields, values)).length > 0) return;
    start.mutate(
      { productId: scope || null, params: toParams(fields, values), key: key.current },
      {
        onSuccess: (r) => {
          key.current = newKey();
          onStarted(r.runId);
        },
      },
    );
  };

  return (
    <Card>
      <CardHeader title="Start a run" />
      <form
        className="space-y-4 p-4"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Agent">
            {(id) => (
              <Select id={id} value={agentId} onChange={(e) => setPicked(e.target.value)}>
                {list.map((c) => (
                  <option key={c.id} value={c.id} disabled={!c.executable}>
                    {c.name}
                    {c.why ? ` — ${c.why}` : ''}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Product">
            {(id) => (
              <Select id={id} value={scope} onChange={(e) => setProductId(e.target.value)}>
                <option value="">None</option>
                {(products.data?.data ?? []).filter((p) => p.status === 'ready').map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>

        {!agentId ? (
          <Notice tone="info" title="No agent can run right now." />
        ) : info.isPending ? (
          <Skeleton className="h-20 w-full" />
        ) : info.isError ? (
          <Notice tone="danger" title={describeError(info.error).message} />
        ) : !info.data.runnable ? (
          <Notice tone="warning" title="This agent has no implementation yet." />
        ) : unsupported ? (
          <Notice tone="warning" title="This agent's input can't be filled in here." />
        ) : (
          fields
            .filter((f) => f.kind !== 'unsupported')
            .map((f) =>
              f.kind === 'boolean' ? (
                <CheckOption key={f.name} checked={Boolean(values[f.name])} onChange={(v) => change(f.name, v)} label={f.label} />
              ) : (
                <Field key={f.name} label={f.required ? f.label : `${f.label} (optional)`} hint={f.hint} error={errors[f.name]}>
                  {(id) => (
                    <Input
                      id={id}
                      type={f.kind === 'text' ? 'text' : 'number'}
                      step={f.kind === 'integer' ? 1 : 'any'}
                      min={f.min}
                      max={f.max}
                      value={String(values[f.name] ?? '')}
                      onChange={(e) => change(f.name, e.target.value)}
                      aria-invalid={!!errors[f.name]}
                    />
                  )}
                </Field>
              ),
            )
        )}

        {start.isError && Object.keys(fieldErrors(start.error)).length === 0 && <Notice tone="danger" title={describeError(start.error).message} />}

        <Button type="submit" size="sm" disabled={!ready || start.isPending}>
          {start.isPending ? <Loader2 className="animate-spin" /> : <Play />} Start
        </Button>
      </form>
    </Card>
  );
}
