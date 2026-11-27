import { Button, Card, Popconfirm, Space, Switch, Tag } from 'antd';
import { Bot, ChevronRight } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useRole, useSaveAgentConfig } from '@/api/queries';
import { StatusTag } from '@/components/antd/small';
import { useAppToast } from '@/state/toast';
import type { AgentSummary } from '@/types/domain';
import {
  developmentStatus,
  ORGANIZATION_LABELS,
  organizationOf,
  runtimeStatus,
} from './registry';

/** Uniform Ant Design Agent Card with development & runtime tags and backend-connected Switch. */
export function AgentCard({ agent: a, selected, onSelect }: { agent: AgentSummary; selected: boolean; onSelect: () => void }) {
  const isAdmin = useRole() === 'admin';
  const toast = useAppToast();
  const saveCfg = useSaveAgentConfig(a.id, null);

  const dev = developmentStatus(a);
  const rt = runtimeStatus(a);
  const org = ORGANIZATION_LABELS[organizationOf(a)];
  const eligibleToToggle = isAdmin && a.built !== false && dev !== 'PLANNED';
  const isEnabled = rt === 'ENABLED' || rt === 'RUNNING' || rt === 'IDLE';

  const doToggle = async (next: boolean) => {
    try {
      await saveCfg.mutateAsync({
        enabled: next,
        providerOverride: null,
        modelOverride: a.assignedModel ?? null,
        temperature: null,
        maxTokens: 2048,
        timeoutS: 120,
        parameters: {},
      });
      toast.success(next ? 'Agent enabled' : 'Agent disabled', a.name);
    } catch (e) {
      toast.error('Cannot update status', describeError(e).message);
    }
  };

  return (
    <Card
      size="small"
      className="h-full"
      style={selected ? { borderColor: '#2563eb' } : undefined}
      bodyStyle={{ display: 'flex', flexDirection: 'column', height: '100%', gap: 10 }}
    >
      <div className="flex items-start justify-between gap-2">
        <button
          type="button"
          onClick={onSelect}
          className="flex min-w-0 flex-1 items-center gap-2 text-left focus-visible:outline-none"
        >
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
            <Bot className="h-4 w-4" aria-hidden />
          </span>
          <span className="truncate text-sm font-semibold hover:underline">{a.name}</span>
        </button>
        <Space size={4} className="shrink-0">
          <StatusTag status={dev} />
          <StatusTag status={rt} />
        </Space>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
        <Tag className="m-0">{org}</Tag>
        <Tag className="m-0">{a.usesAi ? 'AI' : 'Built-in'}</Tag>
        {a.assignedModel && <Tag className="m-0 font-mono">{a.assignedModel}</Tag>}
        {a.assignedTools?.slice(0, 2).map((t) => (
          <Tag key={t} className="m-0 font-mono">{t}</Tag>
        ))}
      </div>

      <div className="mt-auto flex items-center justify-between border-t pt-2.5 text-xs">
        <Space size="small">
          {eligibleToToggle ? (
            !isEnabled || !a.critical ? (
              <Switch
                size="small"
                checked={isEnabled}
                loading={saveCfg.isPending}
                onChange={(next) => void doToggle(next)}
                aria-label={`Toggle ${a.name}`}
              />
            ) : (
              <Popconfirm
                title={`Disable critical agent "${a.name}"?`}
                description="Blocked if active workflows depend on it."
                okText="Disable"
                onConfirm={() => void doToggle(false)}
              >
                <Switch
                  size="small"
                  checked={isEnabled}
                  loading={saveCfg.isPending}
                  aria-label={`Toggle ${a.name}`}
                />
              </Popconfirm>
            )
          ) : (
            <span className="text-[11px] text-muted-foreground">{dev === 'PLANNED' ? 'Planned' : ''}</span>
          )}
        </Space>

        <Button type="link" size="small" onClick={onSelect} icon={<ChevronRight className="h-3.5 w-3.5" />} iconPosition="end">
          Configure
        </Button>
      </div>
    </Card>
  );
}
