import { Card, Empty, Tooltip } from 'antd';
import { Link } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Sourced } from '@/api/services';
import { DataTable } from '@/components/antd/medium';
import { QueryState } from '@/components/shared/QueryState';
import { RunStatusBadge, VerdictBadge } from '@/components/ui/status';
import { ASSESSMENT_TYPE_LABELS, type Assessment } from '@/types/domain';
import { formatDateTime, formatRelative } from '@/lib/utils';

interface RecentAssessmentsProps {
  query: UseQueryResult<Sourced<Assessment[]>, Error>;
  productId: string | null;
  className?: string;
}

const MAX_ROWS = 6;

function recent(items: Assessment[], productId: string | null) {
  return items
    .filter((a) => !productId || a.productId === productId)
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
    .slice(0, MAX_ROWS);
}

export function RecentAssessments({ query, productId, className }: RecentAssessmentsProps) {
  return (
    <Card title="Recent assessments" size="small" className={className}>
      <QueryState
        query={query}
        isEmpty={(items) => recent(items, productId).length === 0}
        empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No assessments yet" />}
      >
        {(items, source) => (
          <DataTable<Assessment>
            rowKey="id"
            pagination={false}
            dataSource={recent(items, productId)}
            columns={[
              {
                title: 'Assessment',
                dataIndex: 'id',
                render: (id) => <span className="font-mono text-xs">{id}</span>,
              },
              {
                title: 'Product',
                dataIndex: 'productName',
                ellipsis: true,
              },
              {
                title: 'Type',
                dataIndex: 'assessmentType',
                render: (t: Assessment['assessmentType']) => (
                  <span className="text-muted-foreground">{ASSESSMENT_TYPE_LABELS[t]}</span>
                ),
              },
              {
                title: 'Status',
                dataIndex: 'status',
                render: (s) => <RunStatusBadge status={s} />,
              },
              {
                title: 'Started',
                dataIndex: 'startedAt',
                render: (ts) => (
                  <Tooltip title={ts ? formatDateTime(ts) : undefined}>
                    <span className="text-xs text-muted-foreground">{ts ? formatRelative(ts) : 'Not started'}</span>
                  </Tooltip>
                ),
              },
              {
                title: 'Verdict',
                dataIndex: 'verdict',
                render: (v) => <VerdictBadge verdict={v} />,
              },
              {
                title: '',
                key: 'action',
                width: 48,
                render: (_, a) =>
                  source === 'live' ? (
                    <Tooltip title="Open product">
                      <Link className="inline-flex h-7 w-7 items-center justify-center" to={`/products/${encodeURIComponent(a.productId)}`} aria-label={`Open ${a.productName}`}>
                        <ChevronRight className="h-4 w-4" aria-hidden />
                      </Link>
                    </Tooltip>
                  ) : null,
              },
            ]}
          />
        )}
      </QueryState>
    </Card>
  );
}
