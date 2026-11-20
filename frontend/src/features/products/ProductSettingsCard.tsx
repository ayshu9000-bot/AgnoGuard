import { useState, type FormEvent } from 'react';
import { KeyRound, Loader2, Plus, Trash2 } from 'lucide-react';
import { useDeleteSetting, useProductSettings, usePutSetting } from '@/api/queries';
import { describeError } from '@/api/errors';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button } from '@/components/ui/button';
import { Card, CardHeader } from '@/components/ui/card';
import { ErrorState, Notice, Skeleton } from '@/components/ui/feedback';
import { CheckOption, Input } from '@/components/ui/form';
import { SegmentedControl } from '@/components/ui/segmented-control';
import type { ProductSetting } from '@/types/domain';

type Scope = 'app' | 'test';

/** Per-product settings: environment variables for the app, and headers for test requests. */
export function ProductSettingsCard({ productId }: { productId: string }) {
  const query = useProductSettings(productId);
  const [scope, setScope] = useState<Scope>('app');

  return (
    <Card>
      <CardHeader title="App settings" />
      <div className="space-y-3 p-4">
        <SegmentedControl
          ariaLabel="Kind"
          value={scope}
          onChange={setScope}
          options={[
            { value: 'app', label: 'Environment' },
            { value: 'test', label: 'Test login' },
          ]}
        />
        <p className="text-xs text-muted-foreground">
          {scope === 'app' ? 'Given to the app in the sandbox. Restart the sandbox to apply.' : 'Headers sent with every test request, e.g. Authorization.'}
        </p>
        {query.isPending ? (
          <Skeleton className="h-16 w-full" />
        ) : query.isError ? (
          <ErrorState error={query.error} compact onRetry={() => void query.refetch()} />
        ) : (
          <>
            {scope === 'app' && query.data.restartNeeded && <Notice tone="warning" title="Changed since the sandbox started. Restart it to apply." />}
            <SettingsList productId={productId} items={query.data.items.filter((i) => i.scope === scope)} />
            <EditOnly>
              <AddSetting productId={productId} scope={scope} suggested={scope === 'app' ? query.data.suggested : []} />
            </EditOnly>
          </>
        )}
      </div>
    </Card>
  );
}

function SettingsList({ productId, items }: { productId: string; items: ProductSetting[] }) {
  const remove = useDeleteSetting(productId);
  if (!items.length) return null;
  return (
    <ul className="divide-y rounded-md border text-sm">
      {items.map((s) => (
        <li key={s.name} className="flex items-center gap-2 px-3 py-2">
          {s.secret && <KeyRound className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-label="Secret" />}
          <span className="min-w-0 flex-1 truncate font-mono text-xs">{s.name}</span>
          <span className="max-w-[40%] truncate font-mono text-xs text-muted-foreground">{s.secret ? s.hint : s.value}</span>
          <EditOnly>
            <button
              type="button"
              className="rounded p-1 text-muted-foreground hover:bg-danger/10 hover:text-danger"
              aria-label={`Remove ${s.name}`}
              onClick={() => remove.mutate({ scope: s.scope, name: s.name })}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </EditOnly>
        </li>
      ))}
    </ul>
  );
}

function AddSetting({ productId, scope, suggested }: { productId: string; scope: Scope; suggested: string[] }) {
  const put = usePutSetting(productId);
  const [name, setName] = useState('');
  const [value, setValue] = useState('');
  const [secret, setSecret] = useState(true);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    put.mutate(
      { scope, name: name.trim(), value, secret },
      {
        onSuccess: () => {
          setName('');
          setValue('');
          setSecret(true);
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="space-y-2" noValidate>
      {suggested.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-xs">
          <span className="text-muted-foreground">Used by the code:</span>
          {suggested.map((s) => (
            <button key={s} type="button" onClick={() => setName(s)} className="rounded border px-1.5 py-0.5 font-mono hover:bg-muted">
              {s}
            </button>
          ))}
        </div>
      )}
      <div className="grid grid-cols-[1fr_1.4fr] gap-2">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={scope === 'app' ? 'NAME' : 'Authorization'}
          aria-label="Name"
          className="font-mono text-xs"
        />
        <Input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          type={secret ? 'password' : 'text'}
          autoComplete="off"
          placeholder={scope === 'app' ? 'value' : 'Bearer …'}
          aria-label="Value"
          className="font-mono text-xs"
        />
      </div>
      <div className="flex items-center justify-between gap-2">
        <CheckOption checked={secret} onChange={setSecret} label={<span className="text-xs">Secret</span>} />
        <Button type="submit" size="sm" variant="outline" disabled={!name.trim() || put.isPending}>
          {put.isPending ? <Loader2 className="animate-spin" /> : <Plus />} Add
        </Button>
      </div>
      {put.isError && <Notice tone="danger" title={describeError(put.error).message} />}
    </form>
  );
}
