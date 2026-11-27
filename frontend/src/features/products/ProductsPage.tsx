import { useMemo, useState } from 'react';
import { Button, Card, Empty, Space, Tooltip } from 'antd';
import { useNavigate } from 'react-router-dom';
import { Boxes, Plus } from 'lucide-react';
import { useProducts } from '@/api/queries';
import { DataTable, SearchFilterBar } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { QueryState } from '@/components/shared/QueryState';
import { formatDateTime, formatRelative } from '@/lib/utils';
import type { Product } from '@/types/domain';
import { AddProductDialog } from './AddProductDialog';
import { CapabilityBadge, ProductStatusBadge, SourceIcon } from './ProductBadges';

export function ProductsPage() {
  const products = useProducts();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');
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
      <PageHeader title="Products" actions={addButton} />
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
          {(items) => <ProductsTable items={items} search={search} onSearchChange={setSearch} typeFilter={typeFilter} onTypeChange={setTypeFilter} onSelect={(id) => navigate(`/products/${id}`)} />}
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
  onSelect,
}: {
  items: Product[];
  search: string;
  onSearchChange: (v: string) => void;
  typeFilter: string;
  onTypeChange: (v: string) => void;
  onSelect: (id: string) => void;
}) {
  const types = useMemo(() => Array.from(new Set(items.map((p) => p.productType))).sort(), [items]);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((p) => {
      if (typeFilter !== 'all' && p.productType !== typeFilter) return false;
      if (!q) return true;
      return p.name.toLowerCase().includes(q) || (p.target?.url ?? '').toLowerCase().includes(q);
    });
  }, [items, search, typeFilter]);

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
        ]}
        showReset={search !== '' || typeFilter !== 'all'}
        onReset={() => {
          onSearchChange('');
          onTypeChange('all');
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
              <Space size="small">
                <SourceIcon type={p.sourceType} />
                <span className="font-medium">{p.name}</span>
              </Space>
            ),
          },
          {
            title: 'Type',
            dataIndex: 'productType',
            render: (v) => <StatusTag status="default" label={v} />,
          },
          {
            title: 'Status',
            key: 'status',
            render: (_, p) => <ProductStatusBadge product={p} />,
          },
          {
            title: 'Capabilities',
            key: 'capabilities',
            render: (_, p) => (
              <Space size={4} wrap>
                {p.capabilities.map((c) => (
                  <Tooltip key={c.key} title={`${c.label}: ${c.reason ?? 'Ready'}`}>
                    <span>
                      <CapabilityBadge status={c.status} />
                    </span>
                  </Tooltip>
                ))}
              </Space>
            ),
          },
          {
            title: 'Target',
            key: 'target',
            render: (_, p) => <span className="font-mono text-xs text-muted-foreground">{p.target?.url ?? '—'}</span>,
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
