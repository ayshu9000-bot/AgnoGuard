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

type Scope = 'app' | 'test';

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
      width={480}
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
            { value: 'test', label: 'Test Authentication Headers' },
          ]}
        />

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
      </div>
    </Drawer>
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
