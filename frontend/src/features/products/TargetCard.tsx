import { useState, type FormEvent } from 'react';
import { Loader2, Pencil, Target } from 'lucide-react';
import { useClearTarget, useSetTarget } from '@/api/queries';
import { describeError } from '@/api/errors';
import { Badge } from '@/components/ui/badge';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ConfirmDialog } from '@/components/ui/dialog';
import { Notice } from '@/components/ui/feedback';
import { CheckOption, Field, Input, Select } from '@/components/ui/form';
import type { Product, TargetEnvironment } from '@/types/domain';
import { formatRelative } from '@/lib/utils';
import { ENVIRONMENT_LABELS } from './ProductBadges';

/**
 * Optional: an app that is already running. Without it, checks wait for the sandbox to build and
 * start the app. A live URL must be explicitly authorised.
 */
export function TargetCard({ product }: { product: Product }) {
  const [editing, setEditing] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const clear = useClearTarget(product.id);

  return (
    <Card>
      <CardHeader
        title="Live URL"
        actions={
          product.target && !editing ? (
            <EditOnly>
              <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
                <Pencil /> Edit
              </Button>
            </EditOnly>
          ) : !product.target ? (
            <span className="text-xs text-muted-foreground">Optional</span>
          ) : undefined
        }
      />
      <div className="p-4">
        {!product.target && !editing ? (
          <div className="space-y-3">
            <p className="text-sm text-muted-foreground">Already running somewhere? Test it there instead of building it.</p>
            <EditOnly>
              <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                Add URL
              </Button>
            </EditOnly>
          </div>
        ) : product.target && !editing ? (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-muted-foreground" aria-hidden />
              <a href={product.target.url} target="_blank" rel="noreferrer noopener" className="truncate font-mono text-sm text-primary hover:underline">
                {product.target.url}
              </a>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge tone={product.target.environment === 'production' ? 'danger' : 'neutral'}>
                {ENVIRONMENT_LABELS[product.target.environment]}
              </Badge>
              Authorised {formatRelative(product.target.authorizedAt)}
            </div>
            <EditOnly>
              <Button variant="ghost" size="sm" className="text-danger hover:bg-danger/10 hover:text-danger" onClick={() => setConfirmRemove(true)}>
                Remove
              </Button>
            </EditOnly>
          </div>
        ) : (
          <TargetForm product={product} onDone={() => setEditing(false)} onCancel={() => setEditing(false)} />
        )}
      </div>
      <ConfirmDialog
        open={confirmRemove}
        onOpenChange={setConfirmRemove}
        title="Remove live URL?"
        description="Checks will wait for the sandbox instead."
        confirmLabel="Remove"
        onConfirm={() => clear.mutate(undefined, { onSuccess: () => setEditing(false) })}
      />
    </Card>
  );
}

function TargetForm({ product, onDone, onCancel }: { product: Product; onDone: () => void; onCancel: () => void }) {
  const [url, setUrl] = useState(product.target?.url ?? '');
  const [environment, setEnvironment] = useState<TargetEnvironment>(product.target?.environment ?? 'development');
  const [authorized, setAuthorized] = useState(false);
  const [touched, setTouched] = useState(false);
  const save = useSetTarget(product.id);

  const urlError = /^https?:\/\/\S+$/.test(url.trim()) ? null : 'Enter an http:// or https:// URL';

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (urlError || !authorized) return;
    save.mutate({ url: url.trim(), environment, authorized }, { onSuccess: onDone });
  };

  return (
    <form onSubmit={submit} className="space-y-3" noValidate>
      <Field label="App URL" error={touched ? urlError : null}>
        {(id) => <Input id={id} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://localhost:3000" aria-invalid={touched && !!urlError} />}
      </Field>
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
      <CheckOption checked={authorized} onChange={setAuthorized} label="I'm allowed to test this app" />
      {touched && !authorized && <p className="text-xs text-danger">Confirm to continue.</p>}
      {environment === 'production' && <Notice tone="warning" title="Load tests are blocked on production." />}
      {save.isError && <Notice tone="danger" title={describeError(save.error).message} />}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" />}
          Save
        </Button>
        <Button variant="ghost" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
