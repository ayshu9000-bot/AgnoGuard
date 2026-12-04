import { useMemo, useState } from 'react';
import { Alert, Button, Card, Descriptions, Empty, Input, Select, Space, Table, Tag } from 'antd';
import { Rocket, RotateCcw, Activity } from 'lucide-react';
import {
  useApproveDeployment,
  useAssessments,
  useDeploymentHealth,
  useDeploymentOptions,
  useDeployments,
  useExecuteDeployment,
  usePlanDeployment,
  useRole,
  useRollbackDeployment,
} from '@/api/queries';
import { describeError } from '@/api/errors';
import { formatRelative } from '@/lib/utils';
import type { DeploymentApproval, DeploymentHealthCheck, DeploymentPlan, DeploymentRecord } from '@/types/deployments';

export interface DeploymentOperationsViewProps {
  productId?: string | null;
}

const STATUS_COLOR: Record<string, string> = {
  healthy: 'green',
  completed: 'green',
  succeeded: 'green',
  running: 'processing',
  in_progress: 'processing',
  pending: 'default',
  degraded: 'orange',
  rolled_back: 'orange',
  failed: 'red',
  unhealthy: 'red',
};
const SEVERITY_COLOR: Record<string, string> = { low: 'default', medium: 'orange', high: 'volcano', critical: 'red' };

const label = (s: string) => s.replace(/[_-]/g, ' ');

/** Controlled releases for one product: plan → approve → deploy, then history, health and rollback. All real data. */
export function DeploymentOperationsView({ productId }: DeploymentOperationsViewProps) {
  if (!productId) {
    return (
      <Card size="small">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Choose a product at the top to see and plan its deployments." />
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      <NewDeployment productId={productId} />
      <History productId={productId} />
    </div>
  );
}

function NewDeployment({ productId }: { productId: string }) {
  const role = useRole();
  const canDeploy = role === 'admin';
  const options = useDeploymentOptions();
  const assessments = useAssessments();
  const latest = useMemo(
    () =>
      [...(assessments.data?.data ?? [])]
        .filter((a) => a.productId === productId)
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt))[0] ?? null,
    [assessments.data, productId],
  );
  const [env, setEnv] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<string | null>(null);
  const [comment, setComment] = useState('');
  const [plan, setPlan] = useState<DeploymentPlan | null>(null);
  const [approval, setApproval] = useState<DeploymentApproval | null>(null);
  const makePlan = usePlanDeployment();
  const approve = useApproveDeployment();
  const execute = useExecuteDeployment();

  const environment = env ?? options.data?.environments[0] ?? null;
  const error = makePlan.error || approve.error || execute.error;
  const reset = () => {
    setPlan(null);
    setApproval(null);
    setComment('');
    makePlan.reset();
    approve.reset();
    execute.reset();
  };

  return (
    <Card
      size="small"
      title={
        <Space size="small">
          <Rocket className="h-4 w-4 text-primary" />
          <span>New deployment</span>
        </Space>
      }
    >
      {!latest ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="This product has no assessment yet. Run one first: a deployment needs its Release Passport." />
      ) : (
        <div className="space-y-3 text-xs">
          <div className="text-muted-foreground">
            From the latest assessment ({formatRelative(latest.createdAt)}, verdict{' '}
            <strong className="text-foreground">{latest.verdict ? latest.verdict.toUpperCase() : 'not decided yet'}</strong>).
          </div>

          {!plan && (
            <Space wrap>
              <Select
                size="small"
                style={{ width: 150 }}
                value={environment}
                onChange={setEnv}
                loading={options.isPending}
                options={(options.data?.environments ?? []).map((e) => ({ value: e, label: label(e) }))}
              />
              <Select
                size="small"
                style={{ width: 190 }}
                value={strategy ?? ''}
                onChange={(v) => setStrategy(v || null)}
                options={[{ value: '', label: 'Recommended strategy' }, ...(options.data?.strategies ?? []).map((s) => ({ value: s, label: label(s) }))]}
              />
              <Button
                type="primary"
                size="small"
                disabled={!canDeploy || !environment}
                loading={makePlan.isPending}
                onClick={() =>
                  makePlan.mutate({ assessment_id: latest.id, target_environment: environment!, strategy_override: strategy }, { onSuccess: setPlan })
                }
              >
                Create plan
              </Button>
              {!canDeploy && <span className="text-muted-foreground">Only admins can deploy.</span>}
            </Space>
          )}

          {error && <Alert type="error" showIcon message={describeError(error).title} description={describeError(error).message} />}

          {plan && (
            <div className="space-y-3">
              <Descriptions size="small" bordered column={{ xs: 1, sm: 2 }}>
                <Descriptions.Item label="Environment">{label(plan.target_environment)}</Descriptions.Item>
                <Descriptions.Item label="Strategy">{label(plan.recommended_strategy)}</Descriptions.Item>
                <Descriptions.Item label="Why" span={2}>{plan.strategy_rationale}</Descriptions.Item>
                <Descriptions.Item label="Passport" span={2}>
                  <span className="font-mono">{plan.passport_id}</span>
                </Descriptions.Item>
              </Descriptions>

              {plan.risks.length > 0 && (
                <div className="space-y-1">
                  <div className="font-semibold">Risks</div>
                  {plan.risks.map((r) => (
                    <div key={r.risk_id} className="flex items-start gap-2 rounded border p-2">
                      <Tag color={SEVERITY_COLOR[r.severity]} className="m-0 uppercase">{r.severity}</Tag>
                      <div>
                        <div className="text-foreground">{r.description}</div>
                        <div className="text-muted-foreground">Mitigation: {r.mitigation}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <Table
                size="small"
                rowKey="step_id"
                pagination={false}
                dataSource={plan.steps}
                columns={[
                  { title: '#', dataIndex: 'order', width: 40 },
                  { title: 'Step', dataIndex: 'name' },
                  { title: 'Target', dataIndex: 'target', render: (t: string) => <span className="font-mono">{t}</span> },
                  { title: 'If it fails', dataIndex: 'rollback_action' },
                ]}
              />

              {!approval ? (
                <Space wrap>
                  <Input size="small" style={{ width: 260 }} placeholder="Comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
                  <Button
                    type="primary"
                    size="small"
                    loading={approve.isPending}
                    onClick={() => approve.mutate({ plan, decision: 'approved', comment }, { onSuccess: setApproval })}
                  >
                    Approve plan
                  </Button>
                  <Button size="small" danger onClick={reset}>
                    Discard
                  </Button>
                </Space>
              ) : execute.data ? (
                <Alert
                  type={execute.data.status === 'failed' ? 'error' : 'success'}
                  showIcon
                  message={`Deployment ${label(execute.data.status)}`}
                  description={execute.data.status_detail}
                  action={<Button size="small" onClick={reset}>New plan</Button>}
                />
              ) : (
                <Space wrap>
                  <Tag color="green">Approved by {approval.decided_by}</Tag>
                  <span className="text-muted-foreground">valid until {new Date(approval.expires_at).toLocaleString()}</span>
                  <Button type="primary" size="small" loading={execute.isPending} onClick={() => execute.mutate({ plan, approval })}>
                    Deploy now
                  </Button>
                  <Button size="small" onClick={reset}>
                    Cancel
                  </Button>
                </Space>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function History({ productId }: { productId: string }) {
  const deployments = useDeployments(productId);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const rows = deployments.data ?? [];
  const selected = rows.find((d) => d.deployment_id === selectedId) ?? rows[0] ?? null;

  return (
    <Card size="small" title="Deployment history">
      {deployments.isError ? (
        <Alert type="error" showIcon message={describeError(deployments.error).message} />
      ) : (
        <Table<DeploymentRecord>
          size="small"
          rowKey="deployment_id"
          loading={deployments.isPending}
          dataSource={rows}
          pagination={{ pageSize: 8, hideOnSinglePage: true }}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No deployments yet." /> }}
          onRow={(d) => ({ onClick: () => setSelectedId(d.deployment_id), className: 'cursor-pointer' })}
          rowClassName={(d) => (d.deployment_id === selected?.deployment_id ? 'ant-table-row-selected' : '')}
          columns={[
            { title: 'Version', dataIndex: 'version', render: (v: string) => <span className="font-mono">{v}</span> },
            { title: 'Environment', dataIndex: 'environment', render: label },
            { title: 'Strategy', dataIndex: 'strategy', render: label },
            { title: 'Status', dataIndex: 'status', render: (s: string) => <Tag color={STATUS_COLOR[s] ?? 'default'}>{label(s)}</Tag> },
            { title: 'Approved by', key: 'by', render: (_, d) => d.approval?.decided_by ?? '—' },
            { title: 'Started', dataIndex: 'started_at', render: (t: string) => (t ? formatRelative(t) : '—') },
          ]}
        />
      )}
      {selected && <DeploymentDetail key={selected.deployment_id} deployment={selected} />}
    </Card>
  );
}

function DeploymentDetail({ deployment: d }: { deployment: DeploymentRecord }) {
  const isAdmin = useRole() === 'admin';
  const health = useDeploymentHealth();
  const rollback = useRollbackDeployment();
  const [reason, setReason] = useState('');
  const checks: DeploymentHealthCheck[] = health.data ?? d.health_checks;
  const canRollBack = isAdmin && !d.rollback && d.status !== 'rolled_back' && Boolean(d.previous_version);

  return (
    <div className="mt-4 space-y-3 border-t pt-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-foreground">{d.version}</span>
        <Tag color={STATUS_COLOR[d.status] ?? 'default'}>{label(d.status)}</Tag>
        <span className="text-muted-foreground">{d.status_detail}</span>
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between">
          <span className="font-semibold">Health</span>
          <Button size="small" icon={<Activity className="h-3 w-3" />} loading={health.isPending} onClick={() => health.mutate(d.deployment_id)}>
            Check now
          </Button>
        </div>
        {health.isError && <Alert type="error" showIcon message={describeError(health.error).message} />}
        <Table
          size="small"
          rowKey="check_id"
          pagination={false}
          dataSource={checks}
          locale={{ emptyText: 'No health checks recorded. Press Check now.' }}
          columns={[
            { title: 'Check', dataIndex: 'check_type', render: label },
            { title: 'Target', dataIndex: 'target', render: (t: string) => <span className="font-mono">{t}</span> },
            { title: 'Status', dataIndex: 'status', render: (s: string) => <Tag color={STATUS_COLOR[s] ?? 'default'}>{label(s)}</Tag> },
            { title: 'Detail', dataIndex: 'detail' },
            { title: 'Latency', dataIndex: 'latency_ms', render: (ms: number) => `${ms.toFixed(1)} ms` },
          ]}
        />
      </div>

      <div className="space-y-1">
        <div className="font-semibold">Logs</div>
        <pre className="max-h-[260px] overflow-auto whitespace-pre-wrap break-words rounded border bg-slate-950 p-2.5 font-mono text-[11px] leading-relaxed text-slate-100">
          {d.logs.length ? d.logs.join('\n') : 'No log lines recorded.'}
        </pre>
      </div>

      {d.rollback ? (
        <Alert
          type="warning"
          showIcon
          message={`Rolled back to ${d.rollback.previous_version} by ${d.rollback.approved_by}`}
          description={`${d.rollback.trigger_reason}${d.rollback.detail ? ` · ${d.rollback.detail}` : ''}`}
        />
      ) : (
        canRollBack && (
          <Space wrap>
            <Input size="small" style={{ width: 280 }} placeholder="Why roll back? (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
            <Button
              size="small"
              danger
              icon={<RotateCcw className="h-3 w-3" />}
              disabled={!reason.trim()}
              loading={rollback.isPending}
              onClick={() => rollback.mutate({ id: d.deployment_id, reason: reason.trim() })}
            >
              Roll back to {d.previous_version}
            </Button>
            {rollback.isError && <span className="text-rose-500">{describeError(rollback.error).message}</span>}
          </Space>
        )
      )}
    </div>
  );
}
