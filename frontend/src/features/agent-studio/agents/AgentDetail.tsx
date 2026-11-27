import { useState, type ReactNode } from 'react';
import { Descriptions, Switch } from 'antd';
import { ArrowLeft, Bot, ShieldCheck, X } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useAgentConfig, useRole, useSaveAgentConfig } from '@/api/queries';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/ui/feedback';
import { SegmentedControl } from '@/components/ui/segmented-control';
import { formatRelative } from '@/lib/utils';
import type { AgentSummary } from '@/types/domain';
import { AgentConfigForm } from './AgentConfigForm';
import {
  availability,
  CATEGORY_LABELS,
  DEV_STATUS_TONE,
  developmentStatus,
  ORGANIZATION_LABELS,
  organizationOf,
  RUNTIME_STATUS_TONE,
  runtimeStatus,
} from './registry';

/** Everything the backend reports about one agent, with functional admin Enable/Disable controls. */
export function AgentDetail({ agent: a, onClose }: { agent: AgentSummary; onClose: () => void }) {
  const av = availability(a);
  const dev = developmentStatus(a);
  const rt = runtimeStatus(a);
  const org = ORGANIZATION_LABELS[organizationOf(a)];
  const isAdmin = useRole() === 'admin';
  const canConfigure = isAdmin && av !== 'planned' && a.usesAi === true;
  const canToggle = isAdmin && a.built !== false;

  const [tab, setTab] = useState<'details' | 'config'>('details');
  const [opened, setOpened] = useState(false);
  const showConfig = canConfigure && tab === 'config';

  const globalConfig = useAgentConfig(a.id, null, canToggle);
  const saveConfig = useSaveAgentConfig(a.id, null);

  const isEnabled = globalConfig.data?.enabled ?? a.state !== 'disabled';

  const handleToggleEnabled = (nextEnabled: boolean) => {
    const cfg = globalConfig.data;
    saveConfig.mutate({
      enabled: nextEnabled,
      providerOverride: cfg?.providerOverride ?? null,
      modelOverride: cfg?.modelOverride ?? null,
      temperature: cfg?.temperature ?? null,
      maxTokens: cfg?.maxTokens ?? 2048,
      timeoutS: cfg?.timeoutS ?? 120,
      parameters: cfg?.parameters ?? {},
    });
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 border-b px-4 py-3">
        <Button variant="ghost" size="icon" className="lg:hidden" onClick={onClose} aria-label="Back to agents">
          <ArrowLeft />
        </Button>
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Bot className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold">{a.name}</h2>
          <div className="mt-0.5 text-xs text-muted-foreground">
            {org} · {CATEGORY_LABELS[a.category]}
          </div>
        </div>
        <Button variant="ghost" size="icon" className="hidden lg:inline-flex" onClick={onClose} aria-label="Close details">
          <X />
        </Button>
      </div>

      {canConfigure && (
        <div className="border-b px-4 py-2">
          <SegmentedControl
            ariaLabel="Agent sections"
            value={tab}
            onChange={(v) => {
              setTab(v);
              if (v === 'config') setOpened(true);
            }}
            options={[
              { value: 'details', label: 'Details' },
              { value: 'config', label: 'Configuration' },
            ]}
          />
        </div>
      )}

      {canConfigure && opened && (
        <div className={showConfig ? 'min-h-0 flex-1 overflow-y-auto p-4' : 'hidden'}>
          <AgentConfigForm agent={a} />
        </div>
      )}

      <div className={showConfig ? 'hidden' : 'min-h-0 flex-1 space-y-5 overflow-y-auto p-4'}>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={DEV_STATUS_TONE[dev]}>{dev}</Badge>
          <Badge tone={RUNTIME_STATUS_TONE[rt]}>{rt}</Badge>
          {av !== 'planned' && <Badge tone="neutral">{a.usesAi ? 'Uses AI' : 'Deterministic'}</Badge>}
          {a.critical && <Badge tone="warning">Critical</Badge>}
        </div>

        {canToggle && (
          <div className="space-y-2 rounded-md border bg-muted/20 p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs">
                <div className="font-medium text-foreground">Runtime Control</div>
                <div className="text-muted-foreground">
                  {isEnabled ? 'Enabled for execution' : 'Disabled'}
                </div>
              </div>
              <Switch
                checked={isEnabled}
                loading={saveConfig.isPending || globalConfig.isPending}
                onChange={handleToggleEnabled}
                checkedChildren="On"
                unCheckedChildren="Off"
              />
            </div>
            {saveConfig.isError && (
              <Notice tone="danger" title={describeError(saveConfig.error).title}>
                {describeError(saveConfig.error).message}
              </Notice>
            )}
          </div>
        )}

        {av === 'planned' && (
          <Notice tone="info" title="Planned">
            Not implemented and cannot be enabled or executed.
          </Notice>
        )}

        {a.summary && <p className="text-sm">{a.summary}</p>}

        <Descriptions column={1} size="small" bordered>
          <Descriptions.Item label="Organization">{org}</Descriptions.Item>
          <Descriptions.Item label="Category">{CATEGORY_LABELS[a.category]}</Descriptions.Item>
          {av !== 'planned' && (
            <Descriptions.Item label="Execution">
              {a.runnable === false ? 'Part of assessment checks' : 'Standalone runnable'}
            </Descriptions.Item>
          )}
          {av === 'disabled' && a.lastEvent && (
            <Descriptions.Item label="Status Detail">{a.lastEvent}</Descriptions.Item>
          )}
          {av === 'available' && a.state === 'idle' && (
            <Descriptions.Item label="Runtime">Ready</Descriptions.Item>
          )}
        </Descriptions>

        {a.rule && (
          <Row label="Rule">
            <span className="flex items-start gap-1.5">
              <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden /> {a.rule}
            </span>
          </Row>
        )}

        {a.state === 'running' && (
          <Row label="Working on">
            {a.currentObjective}
            {a.productName ? ` · ${a.productName}` : ''}
            {a.startedAt ? ` · started ${formatRelative(a.startedAt)}` : ''}
          </Row>
        )}
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className="text-sm">{children}</div>
    </div>
  );
}
