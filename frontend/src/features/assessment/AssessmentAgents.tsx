import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Alert, Button, Descriptions, Drawer, Empty, Input, Skeleton, Space, Tabs, Tag, Timeline, Typography } from 'antd';
import { useAgents, useAgentVersion, useAssessmentAgents, useAgentVersions, useRole } from '@/api/queries';
import { describeError } from '@/api/errors';
import { DataTable } from '@/components/antd/medium';
import { ORGANIZATION_LABELS } from '@/features/agent-studio/agents/registry';
import type { AgentOrganization } from '@/types/domain';
import type { AgentConfigSnapshot, AssessmentAgentItem, AssessmentAgentStatus, ExecutionEventItem } from '@/types/autonomous';

const STATUS: Record<AssessmentAgentStatus, { label: string; color: string }> = {
  selected: { label: 'Selected', color: 'blue' },
  waiting: { label: 'Waiting', color: 'gold' },
  running: { label: 'Running', color: 'processing' },
  completed: { label: 'Completed', color: 'green' },
  completed_no_ai: { label: 'Done · AI not connected', color: 'orange' },
  failed: { label: 'Failed', color: 'red' },
  not_run: { label: 'Not run', color: 'default' },
  not_selected: { label: 'Not selected', color: 'default' },
  disabled: { label: 'Disabled', color: 'orange' },
};

type TabKey = 'selected' | 'running' | 'completed' | 'failed' | 'no_ai' | 'waiting';

const TABS: { key: TabKey; label: string; match: (a: AssessmentAgentItem) => boolean }[] = [
  { key: 'selected', label: 'Assigned', match: (a) => a.selected },
  { key: 'running', label: 'Running', match: (a) => a.selected && a.status === 'running' },
  { key: 'completed', label: 'Completed', match: (a) => a.selected && a.status === 'completed' },
  { key: 'failed', label: 'Failed', match: (a) => a.selected && a.status === 'failed' },
  { key: 'no_ai', label: 'AI not connected', match: (a) => a.selected && a.aiConnected === false },
  { key: 'waiting', label: 'Waiting', match: (a) => a.selected && (a.status === 'waiting' || a.status === 'selected') },
];

const ORDER: Record<AssessmentAgentStatus, number> = {
  running: 0, failed: 1, completed_no_ai: 1, waiting: 2, selected: 3, completed: 4, not_run: 5, not_selected: 6, disabled: 7,
};

export const orgLabel = (org: string | null) => ORGANIZATION_LABELS[org as AgentOrganization] ?? org ?? '—';

/** One plain line: what the agent's own checks found, e.g. "1 passed · 1 couldn't run". */
export function checksLine(a: AssessmentAgentItem): string | null {
  const c = a.checks;
  if (!c || c.passed + c.failed + c.blocked === 0) return null;
  return [c.passed && `${c.passed} passed`, c.failed && `${c.failed} failed`, c.blocked && `${c.blocked} couldn't run`].filter(Boolean).join(' · ');
}

/** What the AI did for this agent in this run, in words. */
export function aiLine(a: AssessmentAgentItem): { text: string; tone: 'muted' | 'ok' | 'warn' } {
  if (a.usesAi === false) return { text: 'No AI · fixed rules', tone: 'muted' };
  if (a.aiConnected === true) return { text: `AI used${a.model ? ` · ${a.model}` : ''}`, tone: 'ok' };
  if (a.aiConnected === false) return { text: 'AI not connected', tone: 'warn' };
  return { text: a.executed ? 'AI not called in this run' : a.model || 'Default model', tone: 'muted' };
}

export function AgentStatusTag({ status }: { status: AssessmentAgentStatus }) {
  const s = STATUS[status] ?? { label: status, color: 'default' };
  return <Tag color={s.color}>{s.label}</Tag>;
}

export function AssessmentAgents({ assessmentId, events }: { assessmentId: string; events: ExecutionEventItem[] }) {
  const query = useAssessmentAgents(assessmentId);
  const [tab, setTab] = useState<TabKey>('selected');
  const [openId, setOpenId] = useState<string | null>(null);

  const items = useMemo(
    () =>
      [...(query.data?.items ?? [])]
        .filter((a) => a.selected)
        .sort((a, b) => ORDER[a.status] - ORDER[b.status] || a.name.localeCompare(b.name)),
    [query.data],
  );
  const open = items.find((a) => a.id === openId) ?? null;

  if (query.isPending) return <Skeleton active paragraph={{ rows: 4 }} />;
  if (query.isError) return <Alert type="error" showIcon message={describeError(query.error).message} />;

  const counts = query.data.counts;
  const shown = items.filter(TABS.find((t) => t.key === tab)!.match);

  return (
    <div className="space-y-2">
      <Space size={6} wrap>
        <Tag color="blue">Assigned {counts.selected}</Tag>
        <Tag color="green">Executed {counts.executed}</Tag>
      </Space>

      <Tabs
        size="small"
        activeKey={tab}
        onChange={(k) => setTab(k as TabKey)}
        items={TABS.filter((t) => t.key === 'selected' || items.some(t.match)).map((t) => ({ key: t.key, label: `${t.label} (${items.filter(t.match).length})` }))}
      />

      <DataTable<AssessmentAgentItem>
        rowKey="id"
        dataSource={shown}
        pagination={{ pageSize: 8 }}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No agents" /> }}
        onRow={(a) => ({ onClick: () => setOpenId(a.id), className: 'cursor-pointer' })}
        columns={[
          {
            title: 'Agent',
            dataIndex: 'name',
            render: (_, a) => (
              <div className="leading-tight">
                <div className="font-medium text-foreground">{a.name}</div>
                <div className="text-[11px] text-muted-foreground">{orgLabel(a.organization)}</div>
              </div>
            ),
          },
          {
            title: 'What It Checks',
            dataIndex: 'tasks',
            render: (t: string[]) => (t.length ? <span className="text-xs text-foreground">{t.join(' · ')}</span> : <span className="text-muted-foreground">—</span>),
          },
          {
            title: 'LLM',
            dataIndex: 'model',
            width: 170,
            render: (_, a) => {
              const ai = aiLine(a);
              const color = ai.tone === 'ok' ? 'text-emerald-500' : ai.tone === 'warn' ? 'text-orange-400' : 'text-muted-foreground';
              return <span className={`text-xs ${color}`}>{ai.text}</span>;
            },
          },
          {
            title: 'Status & Outcome',
            dataIndex: 'status',
            width: 190,
            render: (s: AssessmentAgentStatus, a) => (
              <div className="space-y-0.5">
                {s === 'completed' && (a.checks?.blocked || a.checks?.failed) ? (
                  <Tag color={a.checks?.failed ? 'red' : 'orange'}>{a.checks?.failed ? 'Done · problems found' : 'Done · not everything ran'}</Tag>
                ) : (
                  <AgentStatusTag status={s} />
                )}
                {checksLine(a) && <div className="text-[10px] leading-tight text-muted-foreground">{checksLine(a)}</div>}
                {a.aiConnected === false && a.aiError && (
                  <div className="max-w-[220px] text-[10px] leading-tight text-orange-400" title={a.aiError}>
                    {a.aiError}
                  </div>
                )}
              </div>
            ),
          },
          {
            title: '',
            key: 'view',
            width: 70,
            render: (_, a) => (
              <Button size="small" type="link" onClick={(e) => { e.stopPropagation(); setOpenId(a.id); }}>
                View
              </Button>
            ),
          },
        ]}
      />

      <Drawer open={!!open} size={620} onClose={() => setOpenId(null)} title={open?.name} destroyOnHidden>
        {open && <AgentConfigDrawerBody agent={open} events={events.filter((e) => e.agentId === open.id)} />}
      </Drawer>
    </div>
  );
}

const EVENT_LABELS: Record<string, string> = {
  'agent.selected': 'Selected',
  'task.assigned': 'Task assigned',
  'agent.started': 'Started',
  'model.invoked': 'Model invoked',
  'tool.started': 'Tool started',
  'tool.executed': 'Tool executed',
  'agent.completed': 'Completed',
  'agent.failed': 'Failed',
  'agent.skipped': 'Skipped',
  'agent.handoff': 'Handoff',
};

function eventDetail(e: ExecutionEventItem): string {
  const d = e.details as Record<string, unknown>;
  const parts = [d.tool, d.title, d.stage, d.model, d.to ? `to ${String(d.to)}` : null, d.error].filter(Boolean).map(String);
  if (d.simulated) parts.push('simulated');
  if (e.durationMs != null) parts.push(`${(e.durationMs / 1000).toFixed(1)} s`);
  return parts.join(' · ');
}

function timelineColor(e: ExecutionEventItem): string {
  if (e.severity === 'error' || e.status === 'failed' || e.status === 'error') return 'red';
  if (e.eventType === 'agent.completed') return 'green';
  if (e.eventType === 'agent.started' || e.status === 'running') return 'blue';
  return 'gray';
}

function AgentConfigDrawerBody({ agent, events }: { agent: AssessmentAgentItem; events: ExecutionEventItem[] }) {
  const isAdmin = useRole() === 'admin';
  const navigate = useNavigate();
  const used = useAgentVersion(agent.id, agent.configVersion);
  const versions = useAgentVersions(agent.configVersion == null ? agent.id : null);
  const registry = useAgents();

  // The exact version this assessment was planned with; for agents it did not use, the latest one.
  const fallback = registry.data?.data?.find((a) => a.id === agent.id);
  const version = agent.configVersion != null ? used.data : versions.data?.[0];
  const snap: AgentConfigSnapshot = version?.snapshot ?? {
    provider: fallback?.provider ?? agent.provider,
    model: fallback?.assignedModel ?? agent.model,
    assigned_tools: fallback?.assignedTools ?? agent.tools,
    system_prompt: fallback?.systemPrompt ?? '',
    restrictions: fallback?.rule ? [fallback.rule] : [],
  };
  const loading = agent.configVersion != null ? used.isPending : versions.isPending;

  if (loading) return <Skeleton active paragraph={{ rows: 8 }} />;

  const yesNo = (v: boolean | undefined) => (v == null ? '—' : v ? 'Yes' : 'No');

  return (
    <div className="space-y-4">
      <Space size={6} wrap>
        <AgentStatusTag status={agent.status} />
        {version ? <Tag color="blue">v{version.version}</Tag> : <Tag>Not versioned</Tag>}
        {version && <Tag className="font-mono">prompt {version.promptVersion}</Tag>}
        <Tag>{agent.configVersion != null ? 'Used in this assessment' : 'Current'}</Tag>
      </Space>

      <Descriptions size="small" column={2} bordered>
        <Descriptions.Item label="ID" span={2}><span className="font-mono text-xs">{agent.id}</span></Descriptions.Item>
        <Descriptions.Item label="Organization">{orgLabel(agent.organization)}</Descriptions.Item>
        <Descriptions.Item label="Role">{snap.role || agent.role || '—'}</Descriptions.Item>
        <Descriptions.Item label="Provider">{snap.provider || 'Default'}</Descriptions.Item>
        <Descriptions.Item label="Model"><span className="font-mono text-xs">{snap.model || 'Default'}</span></Descriptions.Item>
        {agent.tasks.length > 0 && <Descriptions.Item label="Task" span={2}>{agent.tasks.join(' · ')}</Descriptions.Item>}
      </Descriptions>

      <div>
        <Typography.Text strong className="text-xs">System prompt</Typography.Text>
        <Input.TextArea
          className="mt-1 font-mono text-xs"
          value={snap.system_prompt || ''}
          placeholder="No system prompt"
          readOnly
          autoSize={{ minRows: 4, maxRows: 14 }}
        />
      </div>

      <Descriptions size="small" column={2} bordered title={<span className="text-xs">Tools and permissions</span>}>
        <Descriptions.Item label="Tools" span={2}>
          <Space size={4} wrap>
            {(snap.assigned_tools ?? []).length ? (snap.assigned_tools ?? []).map((t) => <Tag key={t} className="font-mono text-[11px]">{t}</Tag>) : '—'}
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="Scope">{snap.execution_scope ?? '—'}</Descriptions.Item>
        <Descriptions.Item label="Approval">{yesNo(snap.requires_approval)}</Descriptions.Item>
        <Descriptions.Item label="Read">{yesNo(snap.read_access)}</Descriptions.Item>
        <Descriptions.Item label="Write">{yesNo(snap.write_access)}</Descriptions.Item>
        {(snap.restrictions ?? []).length > 0 && (
          <Descriptions.Item label="Restrictions" span={2}>{(snap.restrictions ?? []).join(' · ')}</Descriptions.Item>
        )}
      </Descriptions>

      <Descriptions size="small" column={2} bordered title={<span className="text-xs">Limits</span>}>
        <Descriptions.Item label="Timeout">{snap.timeout_s != null ? `${snap.timeout_s} s` : '—'}</Descriptions.Item>
        <Descriptions.Item label="Max tokens">{snap.max_tokens ?? '—'}</Descriptions.Item>
        <Descriptions.Item label="Retries">{snap.max_retries ?? '—'}</Descriptions.Item>
        <Descriptions.Item label="Token budget">{snap.token_budget ?? '—'}</Descriptions.Item>
      </Descriptions>

      <div>
        <Typography.Text strong className="text-xs">Activity</Typography.Text>
        {events.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No activity" />
        ) : (
          <Timeline
            className="mt-3"
            items={events.map((e) => ({
              key: e.seq,
              color: timelineColor(e),
              children: (
                <div className="text-xs">
                  <span className="font-medium">{EVENT_LABELS[e.eventType] ?? e.eventType}</span>
                  <span className="ml-2 text-muted-foreground">{new Date(e.timestamp).toLocaleTimeString()}</span>
                  {eventDetail(e) && <div className="text-muted-foreground">{eventDetail(e)}</div>}
                </div>
              ),
            }))}
          />
        )}
      </div>

      {isAdmin && (
        <div className="flex justify-end">
          <Button onClick={() => navigate(`/agent-studio?agent=${encodeURIComponent(agent.id)}`)}>Edit in Agent Studio</Button>
        </div>
      )}
    </div>
  );
}
