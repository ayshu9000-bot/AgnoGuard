import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Boxes, Plus } from 'lucide-react';
import { useProducts } from '@/api/queries';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { QueryState } from '@/components/shared/QueryState';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { EmptyState } from '@/components/ui/feedback';
import { formatDateTime, formatRelative } from '@/lib/utils';
import { AddProductDialog } from './AddProductDialog';
import { VerdictBadge } from '@/components/ui/status';
import { AssessmentStatusBadge, ProductStatusBadge, SourceIcon } from './ProductBadges';

export function ProductsPage() {
  const products = useProducts();
  const navigate = useNavigate();
  const [adding, setAdding] = useState(false);
  const canAdd = products.data?.source === 'live';

  const addButton = (
    <EditOnly>
      <Button onClick={() => setAdding(true)} disabled={!canAdd}>
        <Plus /> Add product
      </Button>
    </EditOnly>
  );

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <PageHeader title="Products" actions={addButton} />
      <Card>
        <QueryState
          query={products}
          isEmpty={(items) => items.length === 0}
          empty={<EmptyState icon={Boxes} title="No products yet" description="Add one from GitHub or a ZIP file." action={canAdd ? addButton : undefined} />}
        >
          {(items) => (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs text-muted-foreground">
                    <th scope="col" className="px-4 py-2 font-medium">Name</th>
                    <th scope="col" className="px-4 py-2 font-medium">Type</th>
                    <th scope="col" className="px-4 py-2 font-medium">Source</th>
                    <th scope="col" className="px-4 py-2 font-medium">Checks</th>
                    <th scope="col" className="px-4 py-2 font-medium">Verdict</th>
                    <th scope="col" className="px-4 py-2 font-medium">Added</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr
                      key={p.id}
                      tabIndex={0}
                      onClick={() => navigate(`/products/${p.id}`)}
                      onKeyDown={(e) => e.key === 'Enter' && navigate(`/products/${p.id}`)}
                      className="cursor-pointer border-b last:border-0 hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none"
                    >
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2 font-medium">
                          <SourceIcon type={p.sourceType} />
                          {p.name}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground">{p.productType}</td>
                      <td className="px-4 py-2.5">
                        <ProductStatusBadge product={p} />
                      </td>
                      <td className="px-4 py-2.5">
                        <AssessmentStatusBadge product={p} />
                      </td>
                      <td className="px-4 py-2.5">
                        <VerdictBadge verdict={p.assessment?.verdict ?? null} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5 text-muted-foreground" title={formatDateTime(p.registeredAt)}>
                        {formatRelative(p.registeredAt)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </QueryState>
      </Card>
      <AddProductDialog open={adding} onOpenChange={setAdding} />
    </div>
  );
}
