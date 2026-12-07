import { useMemo, useState } from 'react';
import { Button, Card, Empty, Space, Tooltip } from 'antd';
import { useNavigate } from 'react-router-dom';
import { Boxes, Plus } from 'lucide-react';
import { useProducts } from '@/api/queries';
import { DataTable, SearchFilterBar } from '@/components/antd/medium';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { QueryState } from '@/components/shared/QueryState';
import { formatDateTime, formatRelative } from '@/lib/utils';
import type { Product } from '@/types/domain';
import { AddProductDialog } from './AddProductDialog';
import { PRODUCT_STATE_LABELS, ProductStatusBadge, SourceIcon, productState, type ProductState } from './ProductBadges';

export function ProductsPage() {
  const products = useProducts();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
  const [stateFilter, setStateFilter] = useState('all');
  const canAdd = products.data?.source === 'live';

  const addButton = (
    <EditOnly>
      <Button type="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setAdding(true)} disabled={!canAdd}>
        Add product
      </Button>
    </EditOnly>
  );

  return (
    <div className="mx-auto max-w-[1440px] space-y-5 p-6">
      <PageHeader title="Products" description={<ProductsSummary items={products.data?.data} />} actions={addButton} />
      <Card>
        <QueryState
          query={products}
          isEmpty={(items) => items.length === 0}
          empty={
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Space direction="vertical" size="small">
                  <span>No products yet. Add one from GitHub or a ZIP file.</span>
                  {canAdd && addButton}
                </Space>
              }
            />
          }
        >
          {(items) => <ProductsTable items={items} search={search} onSearchChange={setSearch} typeFilter={typeFilter} onTypeChange={setTypeFilter} stateFilter={stateFilter} onStateChange={setStateFilter} onSelect={(id) => navigate(`/products/${id}`)} />}
        </QueryState>
      </Card>
      <AddProductDialog open={adding} onOpenChange={setAdding} />
    </div>
  );
}

function ProductsTable({
  items,
  search,
  onSearchChange,
  typeFilter,
  onTypeChange,
  stateFilter,
  onStateChange,
  onSelect,
}: {
  items: Product[];
  search: string;
  onSearchChange: (v: string) => void;
  typeFilter: string;
  onTypeChange: (v: string) => void;
  stateFilter: string;
  onStateChange: (v: string) => void;
  onSelect: (id: string) => void;
}) {
  const types = useMemo(() => Array.from(new Set(items.map((p) => p.productType))).sort(), [items]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((p) => {
      if (typeFilter !== 'all' && p.productType !== typeFilter) return false;
      if (stateFilter !== 'all' && productState(p) !== stateFilter) return false;
      if (!q) return true;
      return p.name.toLowerCase().includes(q) || (p.target?.url ?? '').toLowerCase().includes(q);
    });
  }, [items, search, typeFilter, stateFilter]);
  // Only the statuses that exist in the list, so the filter never offers an empty choice.
  const states = useMemo(() => Array.from(new Set(items.map(productState))), [items]);

  return (
    <div className="space-y-4">
      <SearchFilterBar
        searchValue={search}
        searchPlaceholder="Search products or targets…"
        onSearchChange={onSearchChange}
        filters={[
          {
            key: 'type',
            placeholder: 'All types',
            value: typeFilter,
            onChange: onTypeChange,
            options: [{ label: 'All types', value: 'all' }, ...types.map((t) => ({ label: t, value: t }))],
          },
          {
            key: 'state',
            placeholder: 'All statuses',
            value: stateFilter,
            onChange: onStateChange,
            options: [{ label: 'All statuses', value: 'all' }, ...states.map((s: ProductState) => ({ label: PRODUCT_STATE_LABELS[s], value: s }))],
          },
        ]}
        showReset={search !== '' || typeFilter !== 'all' || stateFilter !== 'all'}
        onReset={() => {
          onSearchChange('');
          onTypeChange('all');
          onStateChange('all');
        }}
      />

      <DataTable<Product>
        rowKey="id"
        dataSource={filtered}
        onRow={(record) => ({
          onClick: () => onSelect(record.id),
          className: 'cursor-pointer',
        })}
        columns={[
          {
            title: 'Name',
            dataIndex: 'name',
            sorter: (a, b) => a.name.localeCompare(b.name),
            render: (_, p) => (
              <div className="flex items-start gap-2">
                <span className="mt-0.5">
                  <SourceIcon type={p.sourceType} />
                </span>
                <div className="min-w-0">
                  <div className="font-medium">{p.name}</div>
                  {p.target?.url && <div className="truncate font-mono text-[11px] text-muted-foreground">{p.target.url}</div>}
                </div>
              </div>
            ),
          },
          {
            title: 'Type',
            dataIndex: 'productType',
            render: (v: string) => <span className="text-sm text-muted-foreground">{v}</span>,
          },
          {
            title: 'Status',
            key: 'status',
            render: (_, p) => <ProductStatusBadge product={p} />,
          },
          {
            title: 'Checks ready',
            key: 'capabilities',
            render: (_, p) => {
              const ready = p.capabilities.filter((c) => c.status === 'ready').length;
              return (
                <Tooltip
                  title={
                    <div className="space-y-0.5">
                      {p.capabilities.map((c) => (
                        <div key={c.key}>
                          {c.label}: {c.status === 'ready' ? 'Ready' : (c.reason ?? c.status)}
                        </div>
                      ))}
                    </div>
                  }
                >
                  <span className={ready === 0 ? 'text-xs text-muted-foreground' : 'text-xs font-medium'}>
                    {ready} of {p.capabilities.length}
                  </span>
                </Tooltip>
              );
            },
          },
          {
            title: 'Added',
            dataIndex: 'registeredAt',
            sorter: (a, b) => new Date(a.registeredAt).getTime() - new Date(b.registeredAt).getTime(),
            render: (ts) => (
              <Tooltip title={formatDateTime(ts)}>
                <span className="text-xs text-muted-foreground">{formatRelative(ts)}</span>
              </Tooltip>
            ),
          },
        ]}
        locale={{
          emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={<span><Boxes className="mr-1 inline h-4 w-4" />No matching products</span>} />,
        }}
      />
    </div>
  );
}

/** One line of counts under the title: what needs the owner's attention. */
function ProductsSummary({ items }: { items: Product[] | undefined }) {
  if (!items || items.length === 0) return null;
  const count = (state: ProductState) => items.filter((p) => productState(p) === state).length;
  const parts = [`${items.length} product${items.length === 1 ? '' : 's'}`];
  if (count('awaiting')) parts.push(`${count('awaiting')} need${count('awaiting') === 1 ? 's' : ''} confirmation`);
  if (count('failed')) parts.push(`${count('failed')} failed`);
  return <>{parts.join(' · ')}</>;
}
