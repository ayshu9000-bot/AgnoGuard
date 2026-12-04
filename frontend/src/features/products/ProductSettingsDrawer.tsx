import { useState, type FormEvent } from 'react';
import { Alert, Button, Drawer, Empty, Input, Segmented, Space, Switch, Tag, Typography } from 'antd';
import { Eye, EyeOff, Lock, Plus, Settings2, Trash2 } from 'lucide-react';
import { useDeleteSetting, useProductSettings, usePutSetting } from '@/api/queries';
import { describeError } from '@/api/errors';
import { useRole } from '@/api/queries';

interface ProductSettingsDrawerProps {
  productId: string;
  open: boolean;
  onClose: () => void;
}

type Scope = 'app' | 'test' | 'login';

export function ProductSettingsDrawer({ productId, open, onClose }: ProductSettingsDrawerProps) {
  const isAdmin = useRole() === 'admin';
  const query = useProductSettings(productId);
  const [scope, setScope] = useState<Scope>('app');
  const [showSecrets, setShowSecrets] = useState<Record<string, boolean>>({});

  const settings = query.data?.items ?? [];
  const filtered = settings.filter((s) => s.scope === scope);

  const toggleSecret = (name: string) => {
    setShowSecrets((prev) => ({ ...prev, [name]: !prev[name] }));
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      size={480}
      title={
        <Space size="small">
          <Settings2 className="h-4 w-4 text-primary" />
          <span>Environment &amp; Secrets Configuration</span>
        </Space>
      }
    >
      <div className="space-y-4">
        <Segmented<Scope>
          block
          value={scope}
          onChange={setScope}
          options={[
            { value: 'app', label: 'App Environment Variables' },
            { value: 'test', label: 'Test Headers' },
            { value: 'login', label: 'Test Login' },
          ]}
        />

        {scope === 'login' ? (
          <TestLoginForm productId={productId} canEdit={isAdmin} />
        ) : (
        <>

        <Typography.Paragraph type="secondary" className="text-xs">
          {scope === 'app'
            ? 'Environment variables injected into the container sandbox. Changes require a sandbox restart to take effect.'
            : 'Custom HTTP headers (e.g. Authorization, X-API-Key) injected into every automated API test execution.'}
        </Typography.Paragraph>

        {scope === 'app' && query.data?.restartNeeded && (
          <Alert
            type="warning"
            showIcon
            message="Sandbox Restart Required"
            description="Configuration has changed since the sandbox was started. Restart the sandbox to apply new variables."
          />
        )}

        {query.isError && (
          <Alert type="error" showIcon message={describeError(query.error).message} />
        )}

        {filtered.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={`No ${scope === 'app' ? 'environment variables' : 'test headers'} configured.`}
          />
        ) : (
          <div className="divide-y rounded-md border">
            {filtered.map((s) => (
              <div key={s.name} className="flex items-center justify-between gap-2 p-2.5 text-xs">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center gap-1.5 font-mono font-medium">
                    {s.secret && <Lock className="h-3 w-3 text-warning shrink-0" />}
                    <span className="truncate">{s.name}</span>
                  </div>
                  <div className="font-mono text-muted-foreground truncate">
                    {s.secret ? (
                      showSecrets[s.name] ? (
                        s.value || s.hint || '••••••••'
                      ) : (
                        <span className="tracking-widest">••••••••</span>
                      )
                    ) : (
                      s.value
                    )}
                  </div>
                </div>

                <Space size={4}>
                  {s.secret && (
                    <Button
                      type="text"
                      size="small"
                      icon={showSecrets[s.name] ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                      onClick={() => toggleSecret(s.name)}
                      title={showSecrets[s.name] ? 'Hide secret' : 'Reveal secret'}
                    />
                  )}
                  {isAdmin && <DeleteSettingButton productId={productId} scope={s.scope} name={s.name} />}
                </Space>
              </div>
            ))}
          </div>
        )}

        {isAdmin && (
          <div className="pt-2">
            <Typography.Text strong className="text-xs block mb-2">
              Add {scope === 'app' ? 'Variable' : 'Header'}
            </Typography.Text>
            <AddSettingForm
              productId={productId}
              scope={scope}
              suggested={scope === 'app' ? query.data?.suggested ?? [] : []}
            />
          </div>
        )}
        </>
        )}
      </div>
    </Drawer>
  );
}

/** The account UI tests sign in with: web (browser) and mobile (Maestro). Fields come from the backend. */
function TestLoginForm({ productId, canEdit }: { productId: string; canEdit: boolean }) {
  const query = useProductSettings(productId);
  const put = usePutSetting(productId);
  const remove = useDeleteSetting(productId);
  const fields = query.data?.loginFields ?? [];
  const saved = new Map((query.data?.items ?? []).filter((s) => s.scope === 'login').map((s) => [s.name, s]));
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const main = fields.filter((f) => ['username', 'password', 'login_path'].includes(f.name));
  const advanced = fields.filter((f) => !main.includes(f));
  const ready = saved.has('username') && saved.has('password');

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      for (const f of fields) {
        if (!(f.name in draft)) continue;
        const value = draft[f.name].trim();
        if (value) await put.mutateAsync({ scope: 'login', name: f.name, value, secret: f.name === 'password' });
        else if (saved.has(f.name)) await remove.mutateAsync({ scope: 'login', name: f.name });
      }
      setDraft({});
    } catch (ex) {
      setErr(describeError(ex).message);
    } finally {
      setBusy(false);
    }
  };

  const field = (f: { name: string; description: string }) => {
    const s = saved.get(f.name);
    const isPw = f.name === 'password';
    return (
      <label key={f.name} className="block space-y-1">
        <span className="font-medium text-foreground">{f.name.replace(/_/g, ' ')}</span>
        <Input
          size="small"
          type={isPw ? 'password' : 'text'}
          disabled={!canEdit}
          value={draft[f.name] ?? (isPw ? '' : s?.value ?? '')}
          placeholder={isPw && s ? `Saved (${s.hint ?? '••••'}). Type to replace.` : f.description}
          onChange={(e) => setDraft((d) => ({ ...d, [f.name]: e.target.value }))}
          className="font-mono"
        />
      </label>
    );
  };

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-3 text-xs">
      <Alert
        type={ready ? 'success' : 'info'}
        showIcon
        message={ready ? 'Test login is set' : 'No test login yet'}
        description={
          ready
            ? 'UI tests sign in with this account first: in the browser for web apps, on the emulator for mobile apps. If signing in fails, the run says so.'
            : 'When the app asks users to sign in, add a test account here so the tests can reach the pages behind the login.'
        }
      />
      {err && <Alert type="error" showIcon message={err} />}
      {main.map(field)}
      {advanced.length > 0 && (
        <div>
          <button type="button" className="text-primary hover:underline" onClick={() => setShowAdvanced((v) => !v)}>
            {showAdvanced ? 'Hide' : 'Show'} optional settings (field selectors, success text)
          </button>
          {showAdvanced && <div className="mt-2 space-y-3">{advanced.map(field)}</div>}
        </div>
      )}
      {canEdit && (
        <div className="flex justify-end gap-2">
          {ready && (
            <Button
              size="small"
              danger
              loading={busy}
              onClick={() => {
                setBusy(true);
                Promise.all([...saved.keys()].map((name) => remove.mutateAsync({ scope: 'login', name })))
                  .catch((ex) => setErr(describeError(ex).message))
                  .finally(() => setBusy(false));
              }}
            >
              Remove login
            </Button>
          )}
          <Button type="primary" size="small" htmlType="submit" loading={busy} disabled={Object.keys(draft).length === 0}>
            Save login
          </Button>
        </div>
      )}
    </form>
  );
}

function DeleteSettingButton({ productId, scope, name }: { productId: string; scope: Scope; name: string }) {
  const remove = useDeleteSetting(productId);
  return (
    <Button
      type="text"
      danger
      size="small"
      icon={<Trash2 className="h-3.5 w-3.5" />}
      loading={remove.isPending}
      onClick={() => remove.mutate({ scope, name })}
      title={`Delete ${name}`}
    />
  );
}

function AddSettingForm({
  productId,
  scope,
  suggested,
}: {
  productId: string;
  scope: Scope;
  suggested: string[];
}) {
  const put = usePutSetting(productId);
  const [name, setName] = useState('');
  const [value, setValue] = useState('');
  const [secret, setSecret] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setErr(null);
    put.mutate(
      { scope, name: name.trim(), value: value.trim(), secret },
      {
        onSuccess: () => {
          setName('');
          setValue('');
          setSecret(false);
        },
        onError: (e) => setErr(describeError(e).message),
      },
    );
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-2.5 rounded-md border bg-muted/20 p-3 text-xs">
      {err && <Alert type="error" showIcon message={err} />}

      {suggested.length > 0 && (
        <div className="space-y-1">
          <span className="text-[11px] text-muted-foreground">Suggested variables:</span>
          <div className="flex flex-wrap gap-1">
            {suggested.map((s) => (
              <Tag
                key={s}
                className="cursor-pointer select-none font-mono text-[10px]"
                onClick={() => setName(s)}
              >
                + {s}
              </Tag>
            ))}
          </div>
        </div>
      )}

      <Input
        size="small"
        placeholder={scope === 'app' ? 'VARIABLE_NAME' : 'Header-Name (e.g. Authorization)'}
        value={name}
        onChange={(e) => setName(e.target.value)}
        className="font-mono"
      />

      <Input
        size="small"
        type={secret ? 'password' : 'text'}
        placeholder={scope === 'app' ? 'Value' : 'Bearer token or API key'}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        className="font-mono"
      />

      <div className="flex items-center justify-between">
        <label className="flex items-center gap-1.5 cursor-pointer text-muted-foreground select-none">
          <Switch size="small" checked={secret} onChange={setSecret} />
          <span>Mask as Secret (Permission-protected)</span>
        </label>
        <Button
          type="primary"
          size="small"
          htmlType="submit"
          loading={put.isPending}
          disabled={!name.trim()}
          icon={<Plus className="h-3 w-3" />}
        >
          Save
        </Button>
      </div>
    </form>
  );
}
