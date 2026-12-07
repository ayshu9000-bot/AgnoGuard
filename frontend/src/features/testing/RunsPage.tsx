import { useMemo, useState } from 'react';
import { Alert, Card, Empty, Skeleton, Tooltip } from 'antd';
import { useNavigate } from 'react-router-dom';
import { FlaskConical, Rocket, ShieldHalf, type LucideIcon } from 'lucide-react';
import { useAllRuns, useOpenFindings } from '@/api/queries';
import { DataTable, SearchFilterBar } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import { QueryState } from '@/components/shared/QueryState';
import { DeploymentOperationsView } from '@/features/deployment/DeploymentOperationsView';
import { formatDateTime, formatRelative } from '@/lib/utils';
import { useWorkspaceStore } from '@/state/workspace';
import type { Finding, TestRunRow } from '@/types/domain';
import { CAPABILITY_LABELS, RunStatusPill } from './RunBadges';
import { summaryLine } from './RunsCard';

type Kind = 'testing' | 'security' | 'deployment';

const KINDS: Record<Kind, { title: string; icon: LucideIcon; capabilities: TestRunRow['capability'][]; query?: string }> = {
  testing: { title: 'Testing', icon: FlaskConical, capabilities: ['ui', 'api', 'performance'] },
  security: { title: 'Security', icon: ShieldHalf, capabilities: ['security'], query: 'security' },
  deployment: { title: 'Controlled Release & Deployment', icon: Rocket, capabilities: ['deployment'], query: 'deployment' },
};

/** Runs across products for one group of checks. Follows the product chosen in the top bar. */
export function RunsPage({ kind }: { kind: Kind }) {
  const { title, capabilities, query } = KINDS[kind];
  const runs = useAllRuns(query);
  const findings = useOpenFindings();
  const navigate = useNavigate();
  const productId = useWorkspaceStore((s) => s.selectedProductId);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');

  const rows = useMemo(() => {
    const base = (runs.data ?? []).filter(
      (r) => capabilities.includes(r.capability) && (!productId || r.productId === productId),
    );
    const q = search.trim().toLowerCase();
    return base.filter((r) => {
      if (statusFilter !== 'all' && r.status !== statusFilter) return false;
      if (!q) return true;
      return (
        (r.productName ?? '').toLowerCase().includes(q) ||
        summaryLine(r).toLowerCase().includes(q) ||
        r.capability.toLowerCase().includes(q)
      );
    });
  }, [runs.data, capabilities, productId, search, statusFilter]);

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader title={title} />

      {kind === 'security' && <OpenFindings query={findings} productId={productId} />}
      {kind === 'deployment' && <DeploymentOperationsView productId={productId} />}

      <Card title="Runs" size="small">
        {runs.isPending ? (
          <Skeleton active paragraph={{ rows: 3 }} />
        ) : runs.isError ? (
          <Alert type="error" message="Failed to load runs" description={String(runs.error)} showIcon />
        ) : (
          <div className="space-y-3">
            <SearchFilterBar
              searchValue={search}
              searchPlaceholder="Search runs or products…"
              onSearchChange={setSearch}
              filters={[
                {
                  key: 'status',
                  placeholder: 'All statuses',
                  value: statusFilter,
                  onChange: setStatusFilter,
                  options: [
                    { label: 'All statuses', value: 'all' },
                    { label: 'Passed', value: 'passed' },
                    { label: 'Failed', value: 'failed' },
                    { label: 'Running', value: 'running' },
                    { label: 'Queued', value: 'queued' },
                    { label: 'Blocked', value: 'blocked' },
                  ],
                },
              ]}
              showReset={search !== '' || statusFilter !== 'all'}
              onReset={() => {
                setSearch('');
                setStatusFilter('all');
              }}
            />

            <DataTable<TestRunRow>
              rowKey="id"
              dataSource={rows}
              onRow={(r) => ({
                onClick: () => navigate(`/runs/${r.id}`),
                className: 'cursor-pointer',
              })}
              columns={[
                {
                  title: 'Product',
                  dataIndex: 'productName',
                  render: (v) => <span className="font-medium">{v}</span>,
                },
                ...(kind === 'testing'
                  ? [
                      {
                        title: 'Suite',
                        dataIndex: 'capability',
                        render: (c: TestRunRow['capability']) => CAPABILITY_LABELS[c],
                      },
                    ]
                  : []),
                {
                  title: 'Status',
                  dataIndex: 'status',
                  render: (_, r) => <RunStatusPill status={r.status} summary={r.summary} />,
                },
                {
                  title: 'Summary',
                  key: 'summary',
                  render: (_, r) => <span className="text-xs text-muted-foreground">{summaryLine(r)}</span>,
                },
                {
                  title: 'Started',
                  dataIndex: 'createdAt',
                  render: (ts) => (
                    <Tooltip title={formatDateTime(ts)}>
                      <span className="text-xs text-muted-foreground">{formatRelative(ts)}</span>
                    </Tooltip>
                  ),
                },
              ]}
              locale={{
                emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No runs yet" />,
              }}
            />
          </div>
        )}
      </Card>
    </div>
  );
}

function OpenFindings({ query, productId }: { query: ReturnType<typeof useOpenFindings>; productId: string | null }) {
  const pick = (items: Finding[]) => items.filter((f) => !productId || f.productId === productId);
  return (
    <Card title="Open Findings" size="small">
      <QueryState
        query={query}
        isEmpty={(page) => pick(page.items).length === 0}
        empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No open findings" />}
      >
        {(page) => (
          <DataTable<Finding>
            rowKey="id"
            dataSource={pick(page.items)}
            columns={[
              {
                title: 'Severity',
                dataIndex: 'severity',
                width: 110,
                render: (sev) => <StatusTag status={sev} label={String(sev).toUpperCase()} />,
              },
              {
                title: 'Finding',
                dataIndex: 'title',
                render: (t) => <span className="font-medium">{t}</span>,
              },
              {
                title: 'Product',
                dataIndex: 'productName',
                render: (p) => <span className="text-xs text-muted-foreground">{p}</span>,
              },
              {
                title: 'Source',
                dataIndex: 'source',
                render: (s) => <span className="font-mono text-xs text-muted-foreground">{s}</span>,
              },
            ]}
          />
        )}
      </QueryState>
    </Card>
  );
}
