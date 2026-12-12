import { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Card, Empty, Space, Tag, Tooltip } from 'antd';
import { Download, RefreshCw } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useAuditExport, useAuditPage } from '@/api/queries';
import { VerifyAuditButton } from './VerifyAuditButton';
import { DataTable, SearchFilterBar } from '@/components/antd/medium';
import { PageHeader } from '@/components/layout/PageHeader';
import { formatDateTime, formatRelative } from '@/lib/utils';
import type { AuditEntry } from '@/types/domain';

const PAGE_SIZE = 25;
const SOURCE_OPTIONS = [
  { label: 'All sources', value: 'all' },
  { label: 'People', value: 'user' },
  { label: 'System', value: 'system' },
];

/** "product.preflight.confirm" -> "Product · preflight confirm": the action in words, with the exact key on hover. */
const humanAction = (action: string) => {
  const [category, ...rest] = action.split('.');
  return `${category[0].toUpperCase()}${category.slice(1)}${rest.length ? ` · ${rest.join(' ')}` : ''}`;
};

const formatValue = (value: unknown): string => {
  if (value === null || value === undefined) return '—';
  if (Array.isArray(value)) return value.length ? value.map(formatValue).join(', ') : '—';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
};

/** Details as small "name value" pairs instead of raw JSON. */
function Details({ details }: { details: Record<string, unknown> | null }) {
  const entries = details ? Object.entries(details) : [];
  if (entries.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <dl className="grid max-w-[640px] grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-xs">
      {entries.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-muted-foreground">{key}</dt>
          <dd className="min-w-0 break-words text-foreground">{formatValue(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AuditLogPage() {
  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  const [category, setCategory] = useState('all');
  const [source, setSource] = useState('all');
  const [page, setPage] = useState(1);

  // Search as the person types, but ask the server only after a short pause.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(search.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);

  const filters = useMemo(
    () => ({ q, category: category === 'all' ? '' : category, source: source === 'all' ? '' : source }),
    [q, category, source],
  );
  const audit = useAuditPage({ ...filters, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE });
  const exportCsv = useAuditExport();
  const data = audit.data;
  const categories = data?.categories ?? [];

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader
        title="Audit log"
        description="Who did what: uploads, builds, test runs, approvals and settings. Entries come from people and from the system itself. Secrets are never shown."
      />

      <Card size="small">
        <SearchFilterBar
          searchValue={search}
          searchPlaceholder="Search who, action or target…"
          onSearchChange={setSearch}
          filters={[
            {
              key: 'category',
              placeholder: 'All categories',
              value: category,
              onChange: (v) => {
                setCategory(v);
                setPage(1);
              },
              options: [{ label: 'All categories', value: 'all' }, ...categories.map((c) => ({ label: c[0].toUpperCase() + c.slice(1), value: c }))],
            },
            {
              key: 'source',
              placeholder: 'All sources',
              value: source,
              onChange: (v) => {
                setSource(v);
                setPage(1);
              },
              options: SOURCE_OPTIONS,
              width: 150,
            },
          ]}
          showReset={search !== '' || category !== 'all' || source !== 'all'}
          onReset={() => {
            setSearch('');
            setCategory('all');
            setSource('all');
            setPage(1);
          }}
          extra={
            <Space size="small">
              <Button icon={<RefreshCw className={`h-3.5 w-3.5 ${audit.isFetching ? 'animate-spin' : ''}`} />} onClick={() => void audit.refetch()}>
                Refresh
              </Button>
              <VerifyAuditButton />
              <Button icon={<Download className="h-3.5 w-3.5" />} loading={exportCsv.isPending} onClick={() => exportCsv.mutate(filters)}>
                Export CSV
              </Button>
            </Space>
          }
        />
      </Card>

      {exportCsv.isError && <Alert type="error" showIcon message="Couldn't export the audit log" description={describeError(exportCsv.error).message} />}
      {audit.isError && (
        <Alert
          type="error"
          showIcon
          message="Couldn't load the audit log"
          description={describeError(audit.error).message}
          action={<Button size="small" onClick={() => void audit.refetch()}>Retry</Button>}
        />
      )}

      <Card size="small" styles={{ body: { padding: 0 } }}>
        <DataTable<AuditEntry>
          rowKey="id"
          loading={audit.isPending || (audit.isFetching && !data)}
          dataSource={data?.items ?? []}
          pagination={{
            current: page,
            pageSize: PAGE_SIZE,
            total: data?.total ?? 0,
            showSizeChanger: false,
            showTotal: (total) => `${total.toLocaleString()} entr${total === 1 ? 'y' : 'ies'}`,
            onChange: setPage,
          }}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No entries match" /> }}
          columns={[
            {
              title: 'When',
              dataIndex: 'ts',
              width: 190,
              render: (ts: string) => (
                <Tooltip title={formatRelative(ts)}>
                  <span className="whitespace-nowrap font-mono text-xs">{formatDateTime(ts)}</span>
                </Tooltip>
              ),
            },
            {
              title: 'Who',
              key: 'who',
              width: 220,
              render: (_, e) => (
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-medium">{e.actor.name}</span>
                    <Tag bordered={false} className="m-0 text-[10px]">
                      {e.actor.kind === 'user' ? 'Person' : 'System'}
                    </Tag>
                  </div>
                  {e.actor.email && <div className="truncate text-xs text-muted-foreground">{e.actor.email}</div>}
                </div>
              ),
            },
            {
              title: 'Action',
              key: 'action',
              width: 230,
              render: (_, e) => (
                <Tooltip title={e.action}>
                  <span className="text-sm font-medium">{humanAction(e.action)}</span>
                </Tooltip>
              ),
            },
            {
              title: 'Target',
              key: 'target',
              width: 240,
              render: (_, e) =>
                e.target.id ? (
                  <div className="min-w-0">
                    {e.target.label && <div className="font-medium">{e.target.label}</div>}
                    <div className="break-all font-mono text-[11px] text-muted-foreground">
                      {e.target.type ? `${e.target.type}: ` : ''}
                      {e.target.id}
                    </div>
                  </div>
                ) : (
                  <span className="text-muted-foreground">—</span>
                ),
            },
            { title: 'Details', key: 'details', render: (_, e) => <Details details={e.details} /> },
          ]}
        />
      </Card>
    </div>
  );
}
