import { Link } from 'react-router-dom';
import { ArrowRight, Construction } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/layout/PageHeader';
import type { NavItem } from '@/components/layout/navigation';

/** One shared, honest state for every navigation item that is not built yet. */
export function ComingSoonPage({ item }: { item: NavItem }) {
  const Icon = item.icon;
  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <PageHeader title={item.label} description={item.summary} />
      <Card className="p-6">
        <div className="flex items-start gap-4">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-muted">
            <Icon className="h-5 w-5 text-muted-foreground" aria-hidden />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold">Not yet available</h2>
              <span className="inline-flex items-center gap-1 rounded border px-1.5 py-px text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                <Construction className="h-3 w-3" aria-hidden /> Planned
              </span>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              This workspace has not been implemented in this release. Nothing on this page reads or changes data.
            </p>
            {item.planned && (
              <>
                <h3 className="mt-4 text-xs font-medium uppercase tracking-wider text-muted-foreground">Planned capabilities</h3>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
                  {item.planned.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              </>
            )}
            <div className="mt-5 flex flex-wrap gap-2">
              <Link to="/" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
                Go to Overview
              </Link>
              <Link to="/agent-studio" className={buttonVariants({ variant: 'ghost', size: 'sm' })}>
                Open Agent Studio <ArrowRight />
              </Link>
            </div>
          </div>
        </div>
      </Card>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-xl p-10 text-center">
      <h1 className="text-lg font-semibold">Page not found</h1>
      <p className="mt-1 text-sm text-muted-foreground">The page you requested does not exist.</p>
      <Link to="/" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-4' })}>
        Back to Overview
      </Link>
    </div>
  );
}
