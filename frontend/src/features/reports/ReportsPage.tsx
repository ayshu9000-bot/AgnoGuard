import { Button, Card, Empty, Space, Tooltip } from 'antd';
import { Link } from 'react-router-dom';
import { Download, FileText } from 'lucide-react';
import { useProducts } from '@/api/queries';
import { productService } from '@/api/services';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import { QueryState } from '@/components/shared/QueryState';
import { formatDateTime, formatRelative } from '@/lib/utils';
import { useWorkspaceStore } from '@/state/workspace';
import type { Product, Verdict } from '@/types/domain';

const VERDICT_LABELS: Record<Verdict, { label: string; status: string }> = {
  pass: { label: 'PASS', status: 'passed' },
  fail: { label: 'FAIL', status: 'failed' },
  inconclusive: { label: 'INCONCLUSIVE', status: 'warning' },
};

/** The latest report of each product. Follows the product chosen in the top bar. */
export function ReportsPage() {
  const products = useProducts();
  const productId = useWorkspaceStore((s) => s.selectedProductId);
  const rows = (items: Product[]) => items.filter((p) => p.assessment?.report && (!productId || p.id === productId));

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader title="Reports" description="Generated assurance verdicts and downloadable compliance artifacts." />
      <Card>
        <QueryState
          query={products}
          isEmpty={(items) => rows(items).length === 0}
          empty={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No reports yet" />}
        >
          {(items) => (
            <DataTable<Product>
              rowKey="id"
              dataSource={rows(items)}
              columns={[
                {
                  title: 'Product',
                  dataIndex: 'name',
                  render: (_, p) => (
                    <Link to={`/products/${p.id}`} className="font-medium hover:underline">
                      {p.name}
                    </Link>
                  ),
                },
                {
                  title: 'Verdict',
                  key: 'verdict',
                  render: (_, p) => {
                    const r = p.assessment!.report!;
                    if (r.status !== 'done') {
                      return <StatusTag status={r.status === 'failed' ? 'failed' : 'running'} label={r.status === 'failed' ? 'Failed' : 'Building'} />;
                    }
                    const v = r.verdict ? VERDICT_LABELS[r.verdict] : null;
                    return v ? <StatusTag status={v.status} label={v.label} /> : '—';
                  },
                },
                {
                  title: 'Version',
                  key: 'version',
                  render: (_, p) => {
                    const r = p.assessment!.report!;
                    return (
                      <span className="text-xs text-muted-foreground">
                        v{r.version}
                        {r.status === 'done' && !r.current ? ' · out of date' : ''}
                      </span>
                    );
                  },
                },
                {
                  title: 'Reason',
                  key: 'reason',
                  render: (_, p) => (
                    <span className="text-xs text-muted-foreground">{p.assessment!.report!.reasons[0] ?? '—'}</span>
                  ),
                },
                {
                  title: 'Generated',
                  key: 'createdAt',
                  render: (_, p) => {
                    const r = p.assessment!.report!;
                    return (
                      <Tooltip title={formatDateTime(r.createdAt)}>
                        <span className="text-xs text-muted-foreground">{formatRelative(r.createdAt)}</span>
                      </Tooltip>
                    );
                  },
                },
                {
                  title: 'Exports',
                  key: 'files',
                  render: (_, p) => {
                    const r = p.assessment!.report!;
                    if (r.status !== 'done') return '—';
                    return (
                      <Space size="small">
                        {r.files.map((f) => (
                          <Tooltip key={f.kind} title={`SHA-256 ${f.sha256}`}>
                            <Button
                              type="link"
                              size="small"
                              href={productService.reportUrl(r.id, f.kind)}
                              target="_blank"
                              rel="noreferrer"
                              icon={f.kind === 'pdf' ? <FileText className="h-3.5 w-3.5" /> : <Download className="h-3.5 w-3.5" />}
                            >
                              {f.kind.toUpperCase()}
                            </Button>
                          </Tooltip>
                        ))}
                      </Space>
                    );
                  },
                },
              ]}
            />
          )}
        </QueryState>
      </Card>
    </div>
  );
}
