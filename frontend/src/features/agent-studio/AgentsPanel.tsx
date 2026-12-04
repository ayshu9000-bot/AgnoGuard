import { useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Drawer, Empty, Space, Tabs, Tag } from 'antd';
import { useAgentPlatforms, useAgents } from '@/api/queries';
import { DataTable, SearchFilterBar } from '@/components/antd/medium';
import type { BadgeTone } from '@/components/ui/badge';
import { QueryState } from '@/components/shared/QueryState';
import type { AgentDevelopmentStatus, AgentOrganization, AgentPlatform, AgentRuntimeBadgeStatus, AgentSummary } from '@/types/domain';
import { AgentConfigView } from './agents/AgentConfigView';
import {
  CATEGORY_LABELS,
  DEV_STATUS_TONE,
  developmentStatus,
  enabled,
  filterAgents,
  isFiltered,
  isShared,
  onPlatform,
  ORGANIZATION_LABELS,
  organizationOf,
  RUNTIME_STATUS_TONE,
  runtimeStatus,
  type Filters,
} from './agents/registry';

const TONE_COLOR: Record<BadgeTone, string> = {
  success: 'green',
  warning: 'orange',
  danger: 'red',
  info: 'blue',
  primary: 'blue',
  accent: 'purple',
  neutral: 'default',
};

const DEV_STATUS_OPTIONS = [
  { label: 'All Dev Statuses', value: 'all' },
  { label: 'PLANNED', value: 'PLANNED' },
  { label: 'IN_DEVELOPMENT', value: 'IN_DEVELOPMENT' },
  { label: 'IMPLEMENTED', value: 'IMPLEMENTED' },
  { label: 'TESTING', value: 'TESTING' },
  { label: 'VERIFIED', value: 'VERIFIED' },
];

const RUNTIME_STATUS_OPTIONS = [
  { label: 'All Runtime Statuses', value: 'all' },
  { label: 'ENABLED', value: 'ENABLED' },
  { label: 'DISABLED', value: 'DISABLED' },
  { label: 'RUNNING', value: 'RUNNING' },
  { label: 'IDLE', value: 'IDLE' },
  { label: 'FAILED', value: 'FAILED' },
  { label: 'UNAVAILABLE', value: 'UNAVAILABLE' },
  { label: 'UNKNOWN', value: 'UNKNOWN' },
];

const ORG_OPTIONS = [
  { label: 'All Organizations', value: 'all' },
  ...(Object.entries(ORGANIZATION_LABELS) as [AgentOrganization, string][]).map(([value, label]) => ({
    label,
    value,
  })),
];

export function AgentsPanel() {
  const agents = useAgents();
  const platforms = useAgentPlatforms().data ?? [];
  return (
    <QueryState
      query={agents}
      isEmpty={(items) => (items ?? []).length === 0}
      empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No agents" />}
    >
      {(items) => <Registry items={items ?? []} platforms={platforms} />}
    </QueryState>
  );
}

function Registry({ items: all, platforms }: { items: AgentSummary[]; platforms: AgentPlatform[] }) {
  const [params, setParams] = useSearchParams();

  // Web and mobile agents are listed apart. Platforms and their names come from the backend.
  const platformIds = useMemo(() => platforms.map((p) => p.id), [platforms]);
  const requested = params.get('platform');
  const platform = platformIds.includes(requested ?? '') ? requested! : (platformIds[0] ?? null);
  const merged = useMemo(
    () => (platform ? all.filter((a) => onPlatform(a, platform, platformIds)) : all),
    [all, platform, platformIds],
  );
  const platformLabel = (id: string) => platforms.find((p) => p.id === id)?.label ?? id;

  const filters: Filters = {
    query: params.get('q') ?? '',
    category: 'all',
    organization: (params.get('org') as AgentOrganization) || 'all',
    status: 'all',
    developmentStatus: (params.get('dev') as AgentDevelopmentStatus) || 'all',
    runtimeStatus: (params.get('runtime') as AgentRuntimeBadgeStatus) || 'all',
  };

  const selectedId = params.get('agent');
  const selected = all.find((a) => a.id === selectedId) ?? null;

  const counts = useMemo(() => {
    let implemented = 0;
    let inDevelopment = 0;
    let planned = 0;
    let on = 0;
    let disabled = 0;
    let running = 0;
    for (const a of merged) {
      const d = developmentStatus(a);
      if (d === 'PLANNED') planned += 1;
      else if (d === 'IN_DEVELOPMENT') inDevelopment += 1;
      else implemented += 1;

      const r = runtimeStatus(a);
      if (r === 'RUNNING') running += 1;
      else if (r === 'ENABLED' || r === 'IDLE') on += 1;
      else if (r === 'DISABLED') disabled += 1;
    }
    return { total: merged.length, implemented, inDevelopment, planned, enabled: on, disabled, running };
  }, [merged]);

  const shown = useMemo(
    () => filterAgents(merged, filters),
    [merged, filters.query, filters.organization, filters.developmentStatus, filters.runtimeStatus],
  );

  const set = (key: string, value: string | null) =>
    setParams(
      (p) => {
        if (value) p.set(key, value);
        else p.delete(key);
        return p;
      },
      { replace: true },
    );

  const clearFilters = () =>
    setParams(
      (p) => {
        p.delete('q');
        p.delete('org');
        p.delete('dev');
        p.delete('runtime');
        return p;
      },
      { replace: true },
    );

  const byOrg = (org: string) => filterAgents(merged, { ...filters, organization: org as Filters['organization'] }).length;

  return (
    <div className="space-y-3">
      {platforms.length > 1 && platform && (
        <Tabs
          type="card"
          activeKey={platform}
          onChange={(k) => set('platform', k)}
          items={platforms.map((p) => ({
            key: p.id,
            label: `${p.label} agents (${all.filter((a) => onPlatform(a, p.id, platformIds)).length})`,
          }))}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-card p-3">
        <SearchFilterBar
          searchValue={filters.query}
          searchPlaceholder="Search agents…"
          onSearchChange={(v) => set('q', v || null)}
          filters={[
            {
              key: 'dev',
              placeholder: 'Dev Status',
              value: filters.developmentStatus ?? 'all',
              options: DEV_STATUS_OPTIONS,
              onChange: (v) => set('dev', v === 'all' ? null : v),
              width: 155,
            },
            {
              key: 'runtime',
              placeholder: 'Runtime Status',
              value: filters.runtimeStatus ?? 'all',
              options: RUNTIME_STATUS_OPTIONS,
              onChange: (v) => set('runtime', v === 'all' ? null : v),
              width: 165,
            },
          ]}
          showReset={isFiltered(filters)}
          onReset={clearFilters}
        />

        <Space size={6} wrap>
          <Tag>All: {counts.total}</Tag>
          <Tag color="green">Implemented: {counts.implemented}</Tag>
          <Tag color="blue">In Dev: {counts.inDevelopment}</Tag>
          <Tag>Planned: {counts.planned}</Tag>
          <Tag color="green">Enabled: {counts.enabled}</Tag>
          <Tag color="orange">Disabled: {counts.disabled}</Tag>
          <Tag color="processing">Running: {counts.running}</Tag>
        </Space>
      </div>

      <Tabs
        size="small"
        activeKey={filters.organization ?? 'all'}
        onChange={(k) => set('org', k === 'all' ? null : k)}
        items={ORG_OPTIONS.map((o) => ({ key: o.value, label: `${o.value === 'all' ? 'All' : o.label} (${byOrg(o.value)})` }))}
      />

      <DataTable<AgentSummary>
        rowKey="id"
        dataSource={shown}
        pagination={{ pageSize: 15 }}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No matching agents" /> }}
        onRow={(a) => ({ onClick: () => set('agent', a.id), className: 'cursor-pointer' })}
        rowClassName={(a) => (a.id === selected?.id ? 'ant-table-row-selected' : '')}
        columns={[
          {
            title: 'Agent',
            dataIndex: 'name',
            render: (_, a) => (
              <div className="leading-tight">
                <div className="font-medium text-foreground">
                  {a.name}
                  {a.custom && <Tag className="ml-2" bordered={false}>Custom</Tag>}
                  {isShared(a, platformIds) && (
                    <Tag className="ml-2" bordered={false} color="cyan" title={`Also listed under ${platformIds.filter((id) => id !== platform).map(platformLabel).join(', ')}`}>
                      Shared
                    </Tag>
                  )}
                </div>
                <div className="font-mono text-[11px] text-muted-foreground">{a.id}</div>
              </div>
            ),
          },
          { title: 'Organization', key: 'org', render: (_, a) => <Tag>{ORGANIZATION_LABELS[organizationOf(a)]}</Tag> },
          { title: 'Role', key: 'role', render: (_, a) => a.role || CATEGORY_LABELS[a.category] || '—' },
          { title: 'Development', key: 'dev', render: (_, a) => <Tag color={TONE_COLOR[DEV_STATUS_TONE[developmentStatus(a)]]}>{developmentStatus(a)}</Tag> },
          { title: 'Runtime', key: 'rt', render: (_, a) => <Tag color={TONE_COLOR[RUNTIME_STATUS_TONE[runtimeStatus(a)]]}>{runtimeStatus(a)}</Tag> },
          {
            title: 'Model',
            key: 'model',
            render: (_, a) =>
              a.usesAi === false ? (
                <span className="text-muted-foreground">No AI</span>
              ) : (
                <span className="font-mono text-xs">{a.assignedModel || 'Default'}{a.provider ? ` · ${a.provider}` : ''}</span>
              ),
          },
          {
            title: 'Tools',
            key: 'tools',
            render: (_, a) => {
              const tools = a.assignedTools ?? [];
              if (!tools.length) return <span className="text-muted-foreground">—</span>;
              return (
                <Space size={4} wrap>
                  {tools.slice(0, 3).map((t) => (
                    <Tag key={t} className="font-mono text-[11px]">{t}</Tag>
                  ))}
                  {tools.length > 3 && <Tag>+{tools.length - 3}</Tag>}
                </Space>
              );
            },
          },
          {
            title: 'Enabled',
            key: 'enabled',
            width: 90,
            render: (_, a) => {
              const on = a.enabled ?? enabled(a);
              return on == null ? <span className="text-muted-foreground">—</span> : <Tag color={on ? 'green' : 'default'}>{on ? 'Yes' : 'No'}</Tag>;
            },
          },
        ]}
      />

      <Drawer
        open={!!selected}
        size={680}
        onClose={() => set('agent', null)}
        title={selected ? `${selected.name} — Configuration` : 'Agent Configuration'}
      >
        {selected && <AgentConfigView agent={selected} onClose={() => set('agent', null)} />}
      </Drawer>
    </div>
  );
}
