import { useState } from 'react';
import { Alert, Button, Card, Col, Empty, Row, Space, Spin, Statistic } from 'antd';
import { Link } from 'react-router-dom';
import { Activity, Building2, FlaskConical, GitBranch, Rocket, RotateCw, ShieldHalf } from 'lucide-react';
import { useCommandCenterOverview } from '@/api/queries';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import { formatRelative } from '@/lib/utils';
import type { AgentHealthItem, EngineeringToolItem } from '@/types/command-center';

type OrgKey = 'qa' | 'security' | 'devops';

interface RoleMapping {
  role: string;
  whatItDoes: string;
  agentId?: string;
  toolsOrAgent: string;
  kind: 'runnable' | 'embedded' | 'tool' | 'planned' | 'missing';
}

const ORG_ROLE_TAXONOMY: Record<OrgKey, { title: string; roles: RoleMapping[] }> = {
  qa: {
    title: 'AI Testing Organization',
    roles: [
      { role: 'Principal QA Lead', whatItDoes: 'Reviews test results and recommends fixes.', agentId: 'qa-lead', toolsOrAgent: 'QA Lead Agent', kind: 'runnable' },
      { role: 'Application & Requirements Analyst', whatItDoes: 'Detects app structure, API specs, and web pages.', toolsOrAgent: 'Discovery Agent', kind: 'embedded' },
      { role: 'Test Planning & Coverage', whatItDoes: 'Turns test requests into checked test plans.', agentId: 'testing-agent', toolsOrAgent: 'Testing Agent', kind: 'runnable' },
      { role: 'Unit, Integration & API', whatItDoes: 'Runs unit tests, API schema checks, and GET chains.', agentId: 'api-actions', toolsOrAgent: 'Pytest, Schemathesis, API Action Agent', kind: 'embedded' },
      { role: 'Browser & E2E', whatItDoes: 'Runs browser user journeys. Mobile not implemented.', agentId: 'ui-journeys', toolsOrAgent: 'Playwright, Browser Use, UI Journey Agent', kind: 'embedded' },
      { role: 'Regression & Fuzz', whatItDoes: 'Fuzzes API endpoints and compares release diffs.', toolsOrAgent: 'Schemathesis', kind: 'tool' },
      { role: 'Performance & Reliability', whatItDoes: 'Runs bounded load and latency tests.', toolsOrAgent: 'Locust', kind: 'tool' },
      { role: 'Test Oracle & Root Cause', whatItDoes: 'Explains failed builds and test runs.', agentId: 'failure-explainer', toolsOrAgent: 'Failure Explainer Agent', kind: 'embedded' },
      { role: 'Independent QA Auditor', whatItDoes: 'Verifies evidence hashes and check consistency.', toolsOrAgent: 'Evidence Auditor Agent', kind: 'embedded' },
    ],
  },
  security: {
    title: 'AI Security and Penetration Testing Organization',
    roles: [
      { role: 'Principal Application Security Lead', whatItDoes: 'Analyzes security findings and prioritizes fixes.', agentId: 'security-lead', toolsOrAgent: 'Security Lead Agent', kind: 'runnable' },
      { role: 'SAST, SCA & Secrets', whatItDoes: 'Scans source code, dependencies, and secrets.', toolsOrAgent: 'Semgrep, Gitleaks, OSV-Scanner', kind: 'tool' },
      { role: 'DAST & API Security', whatItDoes: 'Runs passive scans against sandboxed targets.', toolsOrAgent: 'OWASP ZAP, Schemathesis', kind: 'tool' },
      { role: 'Cloud, Container & IaC', whatItDoes: 'Scans containers, Dockerfiles, and IaC configs.', toolsOrAgent: 'Trivy, Hadolint', kind: 'tool' },
      { role: 'Threat Modelling', whatItDoes: 'Automated threat model generation.', toolsOrAgent: '—', kind: 'missing' },
      { role: 'Red Team', whatItDoes: 'Autonomous offensive penetration testing.', toolsOrAgent: '—', kind: 'missing' },
      { role: 'Exploit Validation', whatItDoes: 'Reads the code to judge if findings are reachable.', agentId: 'reachability', toolsOrAgent: 'Reachability Agent', kind: 'runnable' },
      { role: 'Threat Modelling', whatItDoes: 'Maps trust boundaries and STRIDE threats.', agentId: 'threat-modelling', toolsOrAgent: 'Threat Modelling Agent', kind: 'runnable' },
      { role: 'AI Application Security', whatItDoes: 'Reviews LLM, RAG and MCP code.', agentId: 'ai-security', toolsOrAgent: 'AI Application Security Agent', kind: 'runnable' },
      { role: 'Red Team Planning', whatItDoes: 'Plans attack paths; nothing is executed.', agentId: 'red-team', toolsOrAgent: 'Red Team Agent', kind: 'runnable' },
      { role: 'Blue Team & Policy', whatItDoes: 'Evaluates release rules and fix diffs.', agentId: 'policy-engine', toolsOrAgent: 'Policy Engine Agent, Remediation Agent', kind: 'embedded' },
      { role: 'AI Application Security', whatItDoes: 'LLM prompt and model security scanning.', toolsOrAgent: '—', kind: 'missing' },
      { role: 'Independent Security Auditor', whatItDoes: 'Verifies evidence provenance across checks.', toolsOrAgent: 'Evidence Auditor Agent', kind: 'embedded' },
    ],
  },
  devops: {
    title: 'AI DevOps, Deployment and SRE Organization',
    roles: [
      { role: 'Principal DevOps Architect', whatItDoes: 'Assesses operational health and release readiness.', agentId: 'devops-lead', toolsOrAgent: 'DevOps Lead Agent', kind: 'runnable' },
      { role: 'Requirements Discovery', whatItDoes: 'Detects Dockerfiles, Compose files, and run commands.', toolsOrAgent: 'Discovery Agent', kind: 'embedded' },
      { role: 'Cloud, Infrastructure & Network', whatItDoes: 'Cloud and network provisioning.', toolsOrAgent: '—', kind: 'missing' },
      { role: 'Container Readiness', whatItDoes: 'Lints Dockerfiles and runs isolated sandboxes.', toolsOrAgent: 'Docker Sandbox, Hadolint', kind: 'tool' },
      { role: 'CI/CD & Supply Chain', whatItDoes: 'Inspects CI workflows and package upgrades.', agentId: 'upgrade', toolsOrAgent: 'Upgrade Agent', kind: 'planned' },
      { role: 'Release & Deployment', whatItDoes: 'Runs canary/blue-green rollouts, health checks, and rollback.', toolsOrAgent: 'Deployment Operations', kind: 'embedded' },
    ],
  },
};

const KIND_LABELS: Record<RoleMapping['kind'], { label: string; status: string }> = {
  runnable: { label: 'Agent', status: 'info' },
  embedded: { label: 'Built-in', status: 'default' },
  tool: { label: 'Tool', status: 'default' },
  planned: { label: 'Planned', status: 'warning' },
  missing: { label: 'Not Implemented', status: 'default' },
};

const ORG_ICON: Record<OrgKey, typeof FlaskConical> = {
  qa: FlaskConical,
  security: ShieldHalf,
  devops: Rocket,
};

export function OrganizationsPage() {
  const { data: overview, isLoading, isError, error, refetch, isFetching } = useCommandCenterOverview();
  const [selectedOrg, setSelectedOrg] = useState<OrgKey>('qa');

  if (isLoading) {
    return (
      <div className="flex h-full min-h-[400px] items-center justify-center">
        <Spin tip="Loading organizations..." />
      </div>
    );
  }

  if (isError || !overview) {
    return (
      <div className="mx-auto max-w-4xl p-6">
        <Alert
          type="error"
          showIcon
          message="Failed to load Organizations"
          description={error instanceof Error ? error.message : 'Unable to load organization data.'}
          action={
            <Button size="small" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={() => refetch()}>
              Retry
            </Button>
          }
        />
      </div>
    );
  }

  const agentById = new Map(overview.agent_health.map((a) => [a.agent_id, a]));
  const orchestratorAgent = agentById.get('orchestrator-agent') ?? agentById.get('orchestrator');
  const activeOrgSummary = overview.organizations.find((o) => o.id === selectedOrg);
  const activeTaxonomy = ORG_ROLE_TAXONOMY[selectedOrg];

  const orgAgents = overview.agent_health.filter((a) => {
    const cat = a.category.toLowerCase();
    if (selectedOrg === 'qa') return cat === 'testing' || cat === 'qa';
    if (selectedOrg === 'security') return cat === 'security';
    return cat === 'deployment' || cat === 'monitoring' || cat === 'planning' || cat === 'operations';
  });

  const orgTools: EngineeringToolItem[] = overview.tools.filter((t) => {
    if (selectedOrg === 'qa') return t.category === 'QA';
    if (selectedOrg === 'security') return t.category === 'Security';
    return t.category === 'DevOps' || t.category === 'Shared Infrastructure';
  });

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader
        title="Organizations"
        actions={
          <Space size="small">
            <Button icon={<RotateCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />} onClick={() => refetch()} disabled={isFetching}>
              Refresh
            </Button>
            <Link to="/agent-command-center">
              <Button icon={<Activity className="h-3.5 w-3.5" />}>Command Center</Button>
            </Link>
          </Space>
        }
      />

      {/* Master Engineering Orchestrator */}
      <Card size="small">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <Space align="start" size="middle">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border bg-muted/40">
              <GitBranch className="h-4 w-4" />
            </div>
            <div>
              <Space size="small">
                <span className="text-sm font-semibold">Master Orchestrator</span>
                {orchestratorAgent ? (
                  <StatusTag
                    status={orchestratorAgent.execution_status === 'running' ? 'running' : orchestratorAgent.status}
                    label={
                      orchestratorAgent.execution_status === 'running'
                        ? 'Running'
                        : orchestratorAgent.status === 'healthy'
                          ? 'Ready'
                          : orchestratorAgent.status
                    }
                  />
                ) : (
                  <StatusTag status="default" label="Unknown" />
                )}
              </Space>
              <div className="mt-0.5 text-xs text-muted-foreground" />
            </div>
          </Space>
          <Space size="large" className="text-xs text-muted-foreground">
            <span>
              <strong className="text-foreground">{overview.summary.total_organizations}</strong> Organizations
            </span>
            <span>
              <strong className="text-foreground">{overview.summary.enabled_agents}</strong> / {overview.summary.total_agents} Agents Enabled
            </span>
            <span>
              <strong className="text-foreground">{overview.summary.active_tools_count}</strong> Tools
            </span>
          </Space>
        </div>
      </Card>

      {/* Three Organization Cards */}
      <Row gutter={[16, 16]}>
        {(['qa', 'security', 'devops'] as OrgKey[]).map((key) => {
          const org = overview.organizations.find((o) => o.id === key);
          const taxonomy = ORG_ROLE_TAXONOMY[key];
          const Icon = ORG_ICON[key];
          const isSelected = selectedOrg === key;

          return (
            <Col key={key} xs={24} md={8}>
              <Card
                size="small"
                hoverable
                onClick={() => setSelectedOrg(key)}
                style={isSelected ? { borderColor: '#2563eb' } : undefined}
              >
                <div className="flex items-start justify-between gap-2">
                  <Space size="small">
                    <Icon className="h-4 w-4 text-primary" />
                    <span className="text-sm font-semibold">{taxonomy.title}</span>
                  </Space>
                  <StatusTag status={org?.health ?? 'default'} label={(org?.health ?? 'unknown').toUpperCase()} />
                </div>

                <Row gutter={8} className="mt-3 text-center">
                  <Col span={8}>
                    <Statistic title="Agents" value={org?.registered_agents_count ?? '—'} valueStyle={{ fontSize: 16 }} />
                  </Col>
                  <Col span={8}>
                    <Statistic title="Enabled" value={org?.enabled_agents_count ?? '—'} valueStyle={{ fontSize: 16 }} />
                  </Col>
                  <Col span={8}>
                    <Statistic title="Running" value={org?.running_agents_count ?? '—'} valueStyle={{ fontSize: 16 }} />
                  </Col>
                </Row>

                <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
                  <span className="truncate">{org?.recent_activity ?? 'No recent activity'}</span>
                  <span className="shrink-0 font-medium text-primary">{isSelected ? 'Selected' : 'Select →'}</span>
                </div>
              </Card>
            </Col>
          );
        })}
      </Row>

      {/* Selected Organization Detail */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2">
        <Space size="small">
          <Building2 className="h-4 w-4 text-muted-foreground" />
          <span className="text-base font-semibold">{activeTaxonomy.title}</span>
        </Space>
        {activeOrgSummary && (
          <span className="text-xs text-muted-foreground">
            {activeOrgSummary.enabled_agents_count} enabled · {activeOrgSummary.running_agents_count} running
          </span>
        )}
      </div>

      <Card title="Roles & Capabilities" size="small">
        <DataTable<RoleMapping>
          rowKey="role"
          pagination={false}
          dataSource={activeTaxonomy.roles}
          columns={[
            { title: 'Role', dataIndex: 'role', render: (v) => <span className="font-medium">{v}</span> },
            { title: 'Tools / Agent', dataIndex: 'toolsOrAgent', render: (v) => <span className="text-xs">{v}</span> },
            {
              title: 'Type',
              dataIndex: 'kind',
              render: (k: RoleMapping['kind']) => <StatusTag status={KIND_LABELS[k].status} label={KIND_LABELS[k].label} />,
            },
            {
              title: 'State',
              key: 'state',
              render: (_, r) => {
                const liveAgent = r.agentId ? agentById.get(r.agentId) : undefined;
                if (liveAgent) {
                  return (
                    <Space size={4}>
                      <StatusTag status={liveAgent.execution_status} label={liveAgent.execution_status} />
                      {liveAgent.status === 'degraded' && <StatusTag status="warning" label="degraded" />}
                    </Space>
                  );
                }
                if (r.kind === 'missing') return <span className="text-xs text-muted-foreground">Not implemented</span>;
                if (r.kind === 'planned') return <span className="text-xs text-muted-foreground">Planned</span>;
                return <span className="text-xs text-muted-foreground">Ready</span>;
              },
            },
          ]}
        />
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={12}>
          <Card
            title={`Agents (${orgAgents.length})`}
            size="small"
            extra={
              <Link to="/agent-studio" className="text-xs text-primary hover:underline">
                Agent Studio →
              </Link>
            }
          >
            <DataTable<AgentHealthItem>
              rowKey="agent_id"
              pagination={false}
              dataSource={orgAgents}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No agents registered." /> }}
              columns={[
                {
                  title: 'Agent',
                  dataIndex: 'name',
                  render: (n, a) => (
                    <div>
                      <Space size={6}>
                        <span className="font-medium">{n}</span>
                        {!a.built && <StatusTag status="default" label="Planned" />}
                      </Space>
                      <div className="text-[11px] text-muted-foreground">
                        Last success: {a.last_successful_execution ? formatRelative(a.last_successful_execution) : 'Unknown'}
                      </div>
                    </div>
                  ),
                },
                {
                  title: 'Health',
                  dataIndex: 'status',
                  render: (s) => <StatusTag status={s} label={s} />,
                },
                {
                  title: 'Execution',
                  dataIndex: 'execution_status',
                  render: (s) => <StatusTag status={s} label={s} />,
                },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card title={`Tools (${orgTools.length})`} size="small">
            <DataTable<EngineeringToolItem>
              rowKey="tool_key"
              pagination={false}
              dataSource={orgTools}
              locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No tools assigned." /> }}
              columns={[
                {
                  title: 'Tool',
                  dataIndex: 'name',
                  render: (n, t) => (
                    <div>
                      <Space size={6}>
                        <span className="font-medium">{n}</span>
                        <span className="font-mono text-[11px] text-muted-foreground">{t.version}</span>
                      </Space>
                      <div className="text-[11px] text-muted-foreground">
                        {t.last_execution ? `Last run ${formatRelative(t.last_execution)} (${t.last_execution_result})` : 'No runs recorded'}
                      </div>
                    </div>
                  ),
                },
                {
                  title: 'Availability',
                  dataIndex: 'availability',
                  render: (a) => <StatusTag status={a === 'operational' || a === 'available' ? 'healthy' : a} label={a} />,
                },
              ]}
            />
          </Card>
        </Col>
      </Row>
    </div>
  );
}
