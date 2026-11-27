import { useState } from 'react';
import { Table, Tag } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { RotateCw } from 'lucide-react';
import { useAuditLogs } from '@/api/queries';
import { Button } from '@/components/ui/button';
import { Card, CardBody, CardHeader } from '@/components/ui/card';
import { ErrorState } from '@/components/ui/feedback';
import { Select } from '@/components/ui/form';
import { formatDateTime, formatRelative } from '@/lib/utils';
import type { AuditLogItem } from '@/types/agent-management';

export function AuditLogsPanel() {
  const [actionPrefix, setActionPrefix] = useState<string>('agent.');
  const logs = useAuditLogs({ action: actionPrefix || undefined, limit: 100 });

  const columns: ColumnsType<AuditLogItem> = [
    {
      title: 'Time',
      dataIndex: 'ts',
      key: 'ts',
      width: 140,
      render: (ts: string | null) => (
        <span className="text-xs text-muted-foreground" title={ts ? formatDateTime(ts) : undefined}>
          {ts ? formatRelative(ts) : '—'}
        </span>
      ),
    },
    {
      title: 'Action',
      dataIndex: 'action',
      key: 'action',
      width: 180,
      render: (action: string) => (
        <Tag color={action.includes('blocked') || action.includes('failed') ? 'error' : action.includes('publish') ? 'success' : 'default'}>
          {action}
        </Tag>
      ),
    },
    {
      title: 'Actor',
      dataIndex: 'actor',
      key: 'actor',
      width: 150,
      render: (actor: string) => <span className="font-mono text-xs">{actor}</span>,
    },
    {
      title: 'Target',
      dataIndex: 'target_id',
      key: 'target_id',
      width: 170,
      render: (target: string | null) => <span className="font-mono text-xs">{target ?? '—'}</span>,
    },
    {
      title: 'Details',
      dataIndex: 'detail',
      key: 'detail',
      ellipsis: true,
      render: (detail: Record<string, unknown> | null) => (
        <span className="font-mono text-[11px] text-muted-foreground">
          {detail ? JSON.stringify(detail) : '—'}
        </span>
      ),
    },
  ];

  return (
    <div className="mx-auto max-w-[1280px] space-y-4 p-6">
      <Card>
        <CardHeader
          title="Audit Logs"
          actions={
            <div className="flex items-center gap-2">
              <Select
                aria-label="Filter audit action"
                value={actionPrefix}
                onChange={(e) => setActionPrefix(e.target.value)}
                className="h-8 w-auto text-xs"
              >
                <option value="agent.">Agent actions</option>
                <option value="auth.">Auth actions</option>
                <option value="">All actions</option>
              </Select>
              <Button variant="outline" size="sm" onClick={() => void logs.refetch()} disabled={logs.isFetching}>
                <RotateCw className="h-3.5 w-3.5" /> Refresh
              </Button>
            </div>
          }
        />
        <CardBody className="p-0">
          {logs.isError ? (
            <div className="p-4">
              <ErrorState error={logs.error} compact onRetry={() => void logs.refetch()} />
            </div>
          ) : (
            <Table
              rowKey="id"
              size="small"
              loading={logs.isPending}
              columns={columns}
              dataSource={logs.data ?? []}
              pagination={{ pageSize: 15, showSizeChanger: false }}
              scroll={{ x: 760 }}
            />
          )}
        </CardBody>
      </Card>
    </div>
  );
}
