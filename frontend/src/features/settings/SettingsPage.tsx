import { useState } from 'react';
import { Alert, Button, Card, Col, Descriptions, Input, InputNumber, Row, Select, Skeleton, Tabs } from 'antd';
import { Zap } from 'lucide-react';
import { describeError } from '@/api/errors';
import {
  useAgents,
  useAiSettings,
  useAppConfig,
  useCommandCenterOverview,
  useCredentialRefs,
  useCustomAgents,
  usePlatformStatus,
  useRole,
  useTestAiKey,
} from '@/api/queries';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import { AuditLogsPanel } from '@/features/agent-studio/AuditLogsPanel';
import { PromptEditorPanel } from '@/features/agent-studio/agents/PromptEditorPanel';
import type { EngineeringToolItem, ModelProviderItem } from '@/types/command-center';
import type { CustomAgent } from '@/types/agent-management';
import type { AgentSummary, PlatformComponentStatus } from '@/types/domain';

export function SettingsPage() {
  const ai = useAiSettings();
  const config = useAppConfig();
  const platform = usePlatformStatus();
  const overview = useCommandCenterOverview(60_000);
  const agents = useAgents();
  const customAgents = useCustomAgents();
  const isAdmin = useRole() === 'admin';
  const credRefs = useCredentialRefs(isAdmin);
  const testKey = useTestAiKey();

  const [fallbackModel, setFallbackModel] = useState('');
  const [defaultTemp, setDefaultTemp] = useState<number>(0.2);
  const [defaultMaxTokens, setDefaultMaxTokens] = useState<number>(2048);
  const [defaultTimeout, setDefaultTimeout] = useState<number>(120);
  const [selectedCredRef, setSelectedCredRef] = useState('AGNOGUARD_AI_API_KEY');

  const endpointMap: Record<string, string> = {
    anthropic: 'https://api.anthropic.com/v1',
    openrouter: 'https://openrouter.ai/api/v1',
    ollama: 'https://ollama.com/v1',
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader
        title="Settings"
        description="Configure platform components, AI model providers, credential references, and system prompts."
      />

      <Tabs
        size="small"
        items={[
          {
            key: 'general',
            label: 'General',
            children: config.isPending ? (
              <Skeleton active paragraph={{ rows: 4 }} />
            ) : config.isError ? (
              <Alert
                type="error"
                message="Failed to load settings"
                description={describeError(config.error).message}
                action={
                  <Button size="small" onClick={() => void config.refetch()}>
                    Retry
                  </Button>
                }
                showIcon
              />
            ) : (
              <Row gutter={[16, 16]}>
                <Col xs={24} md={12}>
                  <Card title="Platform Components" size="small">
                    <DataTable<PlatformComponentStatus>
                      rowKey="id"
                      pagination={false}
                      dataSource={platform.data?.data ?? []}
                      columns={[
                        { title: 'Component', dataIndex: 'name' },
                        {
                          title: 'Health',
                          dataIndex: 'health',
                          render: (h) => <StatusTag status={h === 'operational' ? 'healthy' : h} label={h} />,
                        },
                        { title: 'Detail', dataIndex: 'detail' },
                      ]}
                    />
                  </Card>
                </Col>
                <Col xs={24} md={12}>
                  <Card title="Workspace Limits" size="small">
                    <Descriptions column={1} size="small" bordered>
                      <Descriptions.Item label="Max Upload">{config.data.maxUploadMb} MB</Descriptions.Item>
                      <Descriptions.Item label="Max Extracted Size">{config.data.maxExtractedMb} MB</Descriptions.Item>
                      <Descriptions.Item label="Max Files">{config.data.maxFiles.toLocaleString()}</Descriptions.Item>
                      <Descriptions.Item label="GitHub Integration">
                        {config.data.githubTokenSet ? 'Token configured' : 'Public repos only'}
                      </Descriptions.Item>
                    </Descriptions>
                  </Card>
                </Col>
              </Row>
            ),
          },
          {
            key: 'ai-providers',
            label: 'AI Providers',
            children: ai.isPending ? (
              <Skeleton active paragraph={{ rows: 4 }} />
            ) : ai.isError ? (
              <Alert
                type="error"
                message="Failed to load AI provider settings"
                description={describeError(ai.error).message}
                action={
                  <Button size="small" onClick={() => void ai.refetch()}>
                    Retry
                  </Button>
                }
                showIcon
              />
            ) : (
              <Card title="Provider Configuration" size="small">
                <Row gutter={[16, 12]}>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Provider</div>
                    <Input value={ai.data.provider} disabled />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Endpoint</div>
                    <Input value={endpointMap[ai.data.provider] ?? 'Configured in backend/.env'} disabled className="font-mono" />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Model</div>
                    <Input value={ai.data.model} disabled className="font-mono" />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">API Credential Reference</div>
                    <Select
                      value={selectedCredRef}
                      onChange={setSelectedCredRef}
                      className="w-full"
                      options={(credRefs.data ?? [{ ref: 'AGNOGUARD_AI_API_KEY', scope: 'system', configured: ai.data.configured }]).map(
                        (c) => ({
                          label: `${c.ref} (${c.configured ? 'Configured' : 'Not set'})`,
                          value: c.ref,
                        }),
                      )}
                    />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Temperature</div>
                    <InputNumber
                      value={defaultTemp}
                      onChange={(v) => setDefaultTemp(v ?? 0.2)}
                      min={0}
                      max={2}
                      step={0.1}
                      className="w-full"
                    />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Maximum Tokens</div>
                    <InputNumber
                      value={defaultMaxTokens}
                      onChange={(v) => setDefaultMaxTokens(v ?? 2048)}
                      min={256}
                      max={8192}
                      className="w-full"
                    />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Timeout (s)</div>
                    <InputNumber
                      value={defaultTimeout}
                      onChange={(v) => setDefaultTimeout(v ?? 120)}
                      min={10}
                      max={900}
                      className="w-full"
                    />
                  </Col>
                  <Col xs={24} sm={12}>
                    <div className="mb-1 text-xs font-medium text-muted-foreground">Fallback Model</div>
                    <Input
                      value={fallbackModel}
                      onChange={(e) => setFallbackModel(e.target.value)}
                      placeholder="Optional fallback model"
                      className="font-mono"
                    />
                  </Col>
                </Row>

                <div className="mt-4 flex flex-wrap items-center gap-3 border-t pt-3">
                  <Button
                    type="primary"
                    icon={<Zap className="h-3.5 w-3.5" />}
                    disabled={!ai.data.configured || testKey.isPending}
                    loading={testKey.isPending}
                    onClick={() => testKey.mutate(undefined)}
                  >
                    Test Connection
                  </Button>
                  <StatusTag
                    status={ai.data.verified ? 'verified' : ai.data.configured ? 'warning' : 'default'}
                    label={ai.data.verified ? 'Verified' : ai.data.configured ? 'Configured (Untested)' : 'Not Configured'}
                  />
                  {ai.data.keyHint && <span className="font-mono text-xs text-muted-foreground">Hint: {ai.data.keyHint}</span>}
                </div>

                {testKey.data && (
                  <Alert
                    className="mt-3"
                    type={testKey.data.ok ? 'success' : 'error'}
                    message={testKey.data.message}
                    showIcon
                  />
                )}
                {testKey.isError && (
                  <Alert className="mt-3" type="error" message={describeError(testKey.error).message} showIcon />
                )}
              </Card>
            ),
          },
          {
            key: 'models',
            label: 'Model Configuration',
            children: (
              <Card size="small">
                <DataTable<ModelProviderItem>
                  rowKey={(m) => `${m.provider_name}-${m.model_identifier}`}
                  dataSource={overview.data?.model_providers ?? []}
                  columns={[
                    { title: 'Provider', dataIndex: 'provider_name', sorter: (a, b) => a.provider_name.localeCompare(b.provider_name) },
                    {
                      title: 'Model',
                      dataIndex: 'model_identifier',
                      render: (v) => <span className="font-mono text-xs">{v}</span>,
                    },
                    {
                      title: 'Status',
                      key: 'status',
                      render: (_, m) => (
                        <StatusTag
                          status={m.is_active ? 'enabled' : m.availability === 'configured' ? 'info' : 'default'}
                          label={m.is_active ? 'Active' : m.availability}
                        />
                      ),
                    },
                    {
                      title: 'Assigned Agents',
                      dataIndex: 'assigned_agents_count',
                      sorter: (a, b) => a.assigned_agents_count - b.assigned_agents_count,
                    },
                    {
                      title: 'License',
                      dataIndex: 'license',
                      render: (v) => v ?? 'Commercial API',
                    },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'agents',
            label: 'Agent Defaults',
            children: (
              <Card size="small">
                <DataTable<AgentSummary>
                  rowKey="id"
                  dataSource={agents.data?.data ?? []}
                  columns={[
                    { title: 'Agent', dataIndex: 'name', sorter: (a, b) => a.name.localeCompare(b.name) },
                    { title: 'Category', dataIndex: 'category', sorter: (a, b) => a.category.localeCompare(b.category) },
                    {
                      title: 'State',
                      dataIndex: 'state',
                      render: (s) => <StatusTag status={s === 'disabled' ? 'disabled' : 'enabled'} label={s} />,
                    },
                    { title: 'Governance Rule', dataIndex: 'rule' },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'prompts',
            label: 'Prompt Management',
            children: <PromptEditorPanel />,
          },
          {
            key: 'tools',
            label: 'Tool Registry',
            children: (
              <Card size="small">
                <DataTable<EngineeringToolItem>
                  rowKey="id"
                  dataSource={overview.data?.tools ?? []}
                  pagination={{ pageSize: 15 }}
                  columns={[
                    { title: 'Tool', dataIndex: 'name', sorter: (a, b) => a.name.localeCompare(b.name) },
                    {
                      title: 'Version',
                      dataIndex: 'version',
                      render: (v) => <span className="font-mono text-xs">{v}</span>,
                    },
                    { title: 'Category', dataIndex: 'category', sorter: (a, b) => a.category.localeCompare(b.category) },
                    {
                      title: 'Availability',
                      dataIndex: 'availability',
                      render: (a) => (
                        <StatusTag status={a === 'operational' || a === 'available' ? 'healthy' : 'error'} label={a} />
                      ),
                    },
                    { title: 'Last Result', dataIndex: 'last_execution_result' },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'permissions',
            label: 'Permissions',
            children: (
              <Card title="Role Access Control" size="small">
                <DataTable<{ role: string; scope: string }>
                  rowKey="role"
                  pagination={false}
                  dataSource={[
                    { role: 'admin', scope: 'Full platform, user management, agent configuration, approvals, deployment' },
                    { role: 'tester', scope: 'Register products, trigger assessments, run playground checks' },
                    { role: 'viewer', scope: 'Read-only access to products, reports, runs, and audit logs' },
                  ]}
                  columns={[
                    { title: 'Role', dataIndex: 'role', render: (r) => <StatusTag status="info" label={r} /> },
                    { title: 'Permissions', dataIndex: 'scope' },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'limits',
            label: 'Execution Limits',
            children: config.data ? (
              <Card title="Runtime & Sandbox Bounds" size="small">
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label="Sandbox Memory">{config.data.sandboxMemory}</Descriptions.Item>
                  <Descriptions.Item label="Sandbox CPU">{config.data.sandboxCpus} CPU</Descriptions.Item>
                  <Descriptions.Item label="Sandbox TTL">{config.data.sandboxTtlMinutes} min</Descriptions.Item>
                  <Descriptions.Item label="Build Timeout">{config.data.sandboxBuildTimeoutS} s</Descriptions.Item>
                  <Descriptions.Item label="Sandbox Autostart">
                    {config.data.sandboxAutostart ? 'Enabled' : 'Disabled'}
                  </Descriptions.Item>
                  <Descriptions.Item label="Auto-Run Checks">
                    {config.data.autoRunChecks ? 'Enabled' : 'Disabled'}
                  </Descriptions.Item>
                  <Descriptions.Item label="API Test Budget">{config.data.autoApiSeconds} s</Descriptions.Item>
                  <Descriptions.Item label="Performance Test Bounds">
                    {config.data.autoPerfUsers} users · {config.data.autoPerfSeconds} s
                  </Descriptions.Item>
                </Descriptions>
              </Card>
            ) : (
              <Skeleton active paragraph={{ rows: 4 }} />
            ),
          },
          {
            key: 'context',
            label: 'Memory and Context',
            children: (
              <Card size="small">
                <DataTable<CustomAgent>
                  rowKey="id"
                  dataSource={customAgents.data ?? []}
                  columns={[
                    { title: 'Agent', dataIndex: 'name' },
                    {
                      title: 'Product Snapshot',
                      key: 'snapshot',
                      render: (_, c) => (
                        <StatusTag status="info" label={c.context_config?.include_product_snapshot ? 'Included' : 'Excluded'} />
                      ),
                    },
                    {
                      title: 'Findings Context',
                      key: 'findings',
                      render: (_, c) => (
                        <StatusTag status="info" label={c.context_config?.include_findings ? 'Included' : 'Excluded'} />
                      ),
                    },
                    { title: 'Token Budget', dataIndex: 'token_budget' },
                  ]}
                />
              </Card>
            ),
          },
          {
            key: 'notifications',
            label: 'Notifications',
            children: (
              <Card title="Event Streaming" size="small">
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label="Assessment Live Stream (SSE)">
                    Active (/api/v1/assessments/{'{id}'}/events)
                  </Descriptions.Item>
                  <Descriptions.Item label="External Notification Webhooks">Not configured</Descriptions.Item>
                </Descriptions>
              </Card>
            ),
          },
          {
            key: 'audit',
            label: 'Audit Logs',
            children: <AuditLogsPanel />,
          },
        ]}
      />
    </div>
  );
}
