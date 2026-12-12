import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Checkbox, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Switch, Tag, Typography } from 'antd';
import { apiRequest } from '@/api/client';
import { describeError } from '@/api/errors';
import { useCurrentUser, useProducts, useRole, useUsers } from '@/api/queries';
import { DataTable } from '@/components/antd/medium';
import { PageHeader } from '@/components/layout/PageHeader';
import type { Product } from '@/types/domain';
import type { AccessSettings, Engagement, Gate, GateFinding, GateToken, RiskException } from './types';

/**
 * Release decisions in one place. Every rule (who may approve what) is enforced by the
 * backend; buttons here only avoid offering what would be refused.
 */
export function ReleasePage() {
  const products = useProducts();
  const [productId, setProductId] = useState<string>();
  const list = products.data?.data ?? [];
  const product = list.find((p) => p.id === productId) ?? list[0];
  const role = useRole();

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <PageHeader title="Release" description="Can this version ship? Gate result, approvals, accepted risks and permissions." />
      {products.isError && <Failure error={products.error} />}
      <Select
        style={{ width: 360 }}
        aria-label="Product"
        placeholder="Choose a product"
        value={product?.id}
        onChange={setProductId}
        options={list.map((p) => ({ value: p.id, label: p.name }))}
      />
      {product && (
        <div key={product.id} className="space-y-5">
          <GateCard product={product} />
          <ExceptionsCard productId={product.id} />
          <LiveUrlCard product={product} />
          <EngagementsCard product={product} />
          {role === 'admin' && <AccessCard productId={product.id} />}
        </div>
      )}
      <TokensCard />
    </div>
  );
}

function Failure({ error }: { error: unknown }) {
  return <Alert type="error" showIcon message={describeError(error).message} />;
}

/** One request that changes something; everything on the page is then read again. */
function useAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method = 'POST', body }: { path: string; method?: 'POST' | 'PUT' | 'DELETE'; body?: unknown }) =>
      apiRequest<unknown>(path, { method, body }),
    onSettled: () => void queryClient.invalidateQueries(),
  });
}

const useGet = <T,>(path: string, enabled = true) =>
  useQuery({ queryKey: ['release', path], queryFn: ({ signal }) => apiRequest<T>(path, { signal }), enabled });

const STATUS_COLOUR: Record<string, string> = { approved: 'green', pending: 'gold', rejected: 'red', revoked: 'default', killed: 'red' };
const StatusLabel = ({ status }: { status: string }) => <Tag color={STATUS_COLOUR[status]}>{status}</Tag>;
const when = (iso: string) => new Date(iso).toLocaleString();

function GateCard({ product }: { product: Product }) {
  const assessmentId = product.assessment?.id;
  const gate = useGet<Gate>(`/release/assessments/${assessmentId}/gate`, !!assessmentId);
  const action = useAction();
  const role = useRole();
  const [accepting, setAccepting] = useState<GateFinding | null>(null);

  if (!assessmentId) return <Card title="Gate" size="small">This product has no assessment yet.</Card>;
  const data = gate.data;
  const decide = (decision: 'approve' | 'reject') =>
    action.mutate({ path: `/release/assessments/${assessmentId}/approvals`, body: { decision } });

  return (
    <Card
      title="Gate"
      size="small"
      loading={gate.isPending}
      extra={data && <Tag color={data.releasable ? 'green' : 'red'}>{data.releasable ? 'Can ship' : 'Blocked'}</Tag>}
    >
      {gate.isError && <Failure error={gate.error} />}
      {action.isError && <Failure error={action.error} />}
      {data && (
        <Space direction="vertical" className="w-full">
          <Typography.Text>
            Checks: <b>{data.verdict}</b>. Approval: <b>{data.approved ? 'given' : 'not given'}</b>.
          </Typography.Text>
          <ul className="list-disc pl-5 text-sm">
            {data.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
          <Typography.Text type="secondary" className="text-xs">
            Source {data.sourceDigest?.slice(0, 12) ?? 'not recorded'} · build {data.artifactDigest?.slice(0, 12) ?? 'not recorded'} · CI id{' '}
            <Typography.Text copyable className="text-xs">{assessmentId}</Typography.Text>
          </Typography.Text>
          {role === 'admin' && (
            <Space>
              <Button type="primary" disabled={data.verdict !== 'pass' || data.approved} loading={action.isPending} onClick={() => decide('approve')}>
                Approve release
              </Button>
              <Button danger loading={action.isPending} onClick={() => decide('reject')}>
                Reject
              </Button>
            </Space>
          )}
          <DataTable<GateFinding>
            rowKey="fingerprint"
            dataSource={data.findings}
            locale={{ emptyText: 'No findings in the latest runs' }}
            columns={[
              { title: 'Severity', dataIndex: 'severity' },
              { title: 'Check', dataIndex: 'capability' },
              { title: 'Finding', dataIndex: 'title' },
              {
                title: '',
                key: 'accept',
                render: (_, f) =>
                  f.exceptionId ? (
                    <Tag>risk accepted</Tag>
                  ) : (
                    role !== 'viewer' && <Button size="small" onClick={() => setAccepting(f)}>Request exception</Button>
                  ),
              },
            ]}
          />
        </Space>
      )}
      {accepting && <ExceptionModal productId={product.id} finding={accepting} onClose={() => setAccepting(null)} />}
    </Card>
  );
}

function ExceptionModal({ productId, finding, onClose }: { productId: string; finding: GateFinding; onClose: () => void }) {
  const action = useAction();
  const [form] = Form.useForm<{ rationale: string; compensatingControl: string; days: number }>();
  return (
    <Modal open title={`Accept risk: ${finding.title}`} okText="Request" onCancel={onClose} onOk={() => form.submit()} confirmLoading={action.isPending}>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ days: 30 }}
        onFinish={({ days, ...values }) =>
          action.mutate(
            {
              path: `/release/products/${productId}/exceptions`,
              body: { ...values, fingerprint: finding.fingerprint, expiresAt: new Date(Date.now() + days * 86_400_000).toISOString() },
            },
            { onSuccess: onClose },
          )
        }
      >
        <Form.Item name="rationale" label="Why is it acceptable?" rules={[{ required: true, min: 10, message: 'At least 10 characters.' }]}>
          <Input.TextArea rows={3} />
        </Form.Item>
        <Form.Item name="compensatingControl" label="What limits the risk meanwhile?" rules={[{ required: true, min: 5, message: 'At least 5 characters.' }]}>
          <Input />
        </Form.Item>
        <Form.Item name="days" label="Expires after (days)" rules={[{ required: true }]}>
          <InputNumber min={1} max={89} />
        </Form.Item>
        {action.isError && <Failure error={action.error} />}
      </Form>
    </Modal>
  );
}

function ExceptionsCard({ productId }: { productId: string }) {
  const rows = useGet<RiskException[]>(`/release/products/${productId}/exceptions`);
  const action = useAction();
  const role = useRole();
  const me = useCurrentUser().data?.data.id;
  return (
    <Card title="Accepted risks" size="small">
      {rows.isError && <Failure error={rows.error} />}
      {action.isError && <Failure error={action.error} />}
      <DataTable<RiskException>
        rowKey="id"
        loading={rows.isPending}
        dataSource={rows.data}
        locale={{ emptyText: 'No exceptions requested' }}
        columns={[
          { title: 'Reason', dataIndex: 'rationale' },
          { title: 'Control', dataIndex: 'compensatingControl' },
          { title: 'Expires', dataIndex: 'expiresAt', render: when },
          { title: 'Status', dataIndex: 'status', render: (s: string) => <StatusLabel status={s} /> },
          {
            title: '',
            key: 'actions',
            render: (_, row) =>
              role === 'admin' && (
                <Space>
                  {row.status === 'pending' && row.requestedBy !== me && (
                    <>
                      <Button size="small" onClick={() => action.mutate({ path: `/release/exceptions/${row.id}/decision`, body: { decision: 'approve' } })}>
                        Approve
                      </Button>
                      <Button size="small" onClick={() => action.mutate({ path: `/release/exceptions/${row.id}/decision`, body: { decision: 'reject' } })}>
                        Reject
                      </Button>
                    </>
                  )}
                  {row.status === 'pending' && row.requestedBy === me && <Typography.Text type="secondary">Another admin decides</Typography.Text>}
                  {row.status === 'approved' && (
                    <Popconfirm title="Revoke this exception?" onConfirm={() => action.mutate({ path: `/release/exceptions/${row.id}/revoke` })}>
                      <Button size="small" danger>Revoke</Button>
                    </Popconfirm>
                  )}
                </Space>
              ),
          },
        ]}
      />
    </Card>
  );
}

function LiveUrlCard({ product }: { product: Product }) {
  const action = useAction();
  const role = useRole();
  const pending = product.pendingTarget;
  return (
    <Card title="Live URL" size="small">
      {action.isError && <Failure error={action.error} />}
      {pending ? (
        <Space wrap>
          <Typography.Text>
            Waiting for approval: <b>{pending.url}</b> ({pending.environment})
          </Typography.Text>
          {role === 'admin' && (
            <>
              <Popconfirm
                title="Allow tests and the Workbench to reach this address?"
                onConfirm={() => action.mutate({ path: `/products/${product.id}/target/approve`, body: { url: pending.url } })}
              >
                <Button type="primary" size="small">Approve</Button>
              </Popconfirm>
              <Button size="small" onClick={() => action.mutate({ path: `/products/${product.id}/target`, method: 'DELETE' })}>
                Reject
              </Button>
            </>
          )}
        </Space>
      ) : (
        <Typography.Text type="secondary">{product.target ? `Approved: ${product.target.url}` : 'No live URL set.'}</Typography.Text>
      )}
    </Card>
  );
}

function EngagementsCard({ product }: { product: Product }) {
  const rows = useGet<Engagement[]>(`/release/products/${product.id}/pentest-engagements`);
  const action = useAction();
  const role = useRole();
  const me = useCurrentUser().data?.data.id;
  const [url, setUrl] = useState(product.sandbox?.url ?? product.target?.url ?? '');
  const [hours, setHours] = useState(4);
  const request = () =>
    action.mutate({
      path: `/release/products/${product.id}/pentest-engagements`,
      body: { targetUrl: url, startsAt: new Date().toISOString(), endsAt: new Date(Date.now() + hours * 3_600_000).toISOString() },
    });
  return (
    <Card title="Pentest permission (needed for audit mode)" size="small">
      {rows.isError && <Failure error={rows.error} />}
      {action.isError && <Failure error={action.error} />}
      {role !== 'viewer' && (
        <Space wrap className="mb-3">
          <Input aria-label="Target URL" placeholder="Sandbox or approved live URL" value={url} onChange={(e) => setUrl(e.target.value)} style={{ width: 340 }} />
          <InputNumber aria-label="Hours" min={1} max={336} value={hours} onChange={(v) => setHours(v ?? 4)} addonAfter="hours" />
          <Button onClick={request} disabled={!url} loading={action.isPending}>
            Request
          </Button>
        </Space>
      )}
      <DataTable<Engagement>
        rowKey="id"
        loading={rows.isPending}
        dataSource={rows.data}
        locale={{ emptyText: 'No pentest has been requested' }}
        columns={[
          { title: 'Target', dataIndex: 'targetUrl' },
          { title: 'From', dataIndex: 'startsAt', render: when },
          { title: 'Until', dataIndex: 'endsAt', render: when },
          { title: 'Status', dataIndex: 'status', render: (s: string) => <StatusLabel status={s} /> },
          {
            title: '',
            key: 'actions',
            render: (_, row) => (
              <Space>
                {row.status === 'pending' && role === 'admin' && row.requestedBy !== me && (
                  <Button size="small" onClick={() => action.mutate({ path: `/release/pentest-engagements/${row.id}/decision`, body: { decision: 'approve' } })}>
                    Approve
                  </Button>
                )}
                {row.status === 'approved' && role !== 'viewer' && (
                  <Button size="small" danger onClick={() => action.mutate({ path: `/release/pentest-engagements/${row.id}/kill` })}>
                    Stop now
                  </Button>
                )}
              </Space>
            ),
          },
        ]}
      />
    </Card>
  );
}

function AccessCard({ productId }: { productId: string }) {
  const access = useGet<AccessSettings>(`/products/${productId}/access`);
  const users = useUsers();
  const action = useAction();
  const save = (next: AccessSettings) => action.mutate({ path: `/products/${productId}/access`, method: 'PUT', body: next });
  const data = access.data;
  return (
    <Card title="Who can see this product" size="small" loading={access.isPending}>
      {access.isError && <Failure error={access.error} />}
      {action.isError && <Failure error={action.error} />}
      {data && (
        <Space direction="vertical">
          <Space>
            <Switch aria-label="Restrict to members" loading={action.isPending} checked={data.restricted} onChange={(restricted) => save({ ...data, restricted })} />
            <Typography.Text>{data.restricted ? 'Only admins and the people ticked below' : 'Everyone who can sign in'}</Typography.Text>
          </Space>
          {data.restricted && (
            <Checkbox.Group
              disabled={action.isPending}
              value={data.memberIds}
              onChange={(memberIds) => save({ ...data, memberIds: memberIds as string[] })}
              options={(users.data ?? []).filter((u) => u.role !== 'admin').map((u) => ({ value: u.id, label: `${u.name} (${u.email})` }))}
            />
          )}
        </Space>
      )}
    </Card>
  );
}

function TokensCard() {
  const tokens = useGet<GateToken[]>('/release/tokens');
  const queryClient = useQueryClient();
  const role = useRole();
  const action = useAction();
  const [name, setName] = useState('');
  const create = useMutation({
    mutationFn: () => apiRequest<{ token: string }>('/release/tokens', { method: 'POST', body: { name } }),
    onSuccess: () => {
      setName('');
      void queryClient.invalidateQueries({ queryKey: ['release', '/release/tokens'] });
    },
  });
  return (
    <Card title="CI tokens (read the gate only, 30 days)" size="small">
      {tokens.isError && <Failure error={tokens.error} />}
      {create.isError && <Failure error={create.error} />}
      {action.isError && <Failure error={action.error} />}
      {role !== 'viewer' && (
        <Space className="mb-3">
          <Input aria-label="Token name" placeholder="e.g. jenkins" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
          <Button onClick={() => create.mutate()} disabled={!name} loading={create.isPending}>
            Create
          </Button>
        </Space>
      )}
      {create.data && (
        <Alert
          type="success"
          showIcon
          className="mb-3"
          message="Copy this token now. It is not shown again."
          description={<Typography.Text copyable code>{create.data.token}</Typography.Text>}
        />
      )}
      <DataTable<GateToken>
        rowKey="id"
        loading={tokens.isPending}
        dataSource={tokens.data}
        locale={{ emptyText: 'No tokens' }}
        columns={[
          { title: 'Name', dataIndex: 'name' },
          { title: 'Expires', dataIndex: 'expiresAt', render: when },
          {
            title: '',
            key: 'revoke',
            render: (_, t) =>
              t.revoked ? (
                <Tag>revoked</Tag>
              ) : (
                role !== 'viewer' && (
                  <Button size="small" danger onClick={() => action.mutate({ path: `/release/tokens/${t.id}`, method: 'DELETE' })}>
                    Revoke
                  </Button>
                )
              ),
          },
        ]}
      />
    </Card>
  );
}
