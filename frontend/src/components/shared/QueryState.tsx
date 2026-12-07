import type { ReactNode } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { BackendNotConfiguredError } from '@/api/errors';
import type { DataSource, Sourced } from '@/api/services';
import { ErrorState, Skeleton } from '@/components/ui/feedback';

interface QueryStateProps<T> {
  query: UseQueryResult<Sourced<T>, Error>;
  empty: ReactNode;
  isEmpty?: (data: T) => boolean;
  children: (data: T, source: DataSource) => ReactNode;
  skeletonRows?: number;
}

/** Consistent loading / error / empty / data handling for every backend-backed section. */
export function QueryState<T>({ query, empty, isEmpty, children, skeletonRows = 3 }: QueryStateProps<T>) {
  if (query.isPending) {
    return (
      <div className="space-y-2 p-4" aria-busy="true">
        {Array.from({ length: skeletonRows }, (_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
    );
  }

  if (query.isError) {
    const retry = query.error instanceof BackendNotConfiguredError ? undefined : () => void query.refetch();
    return (
      <div className="p-4">
        <ErrorState error={query.error} compact onRetry={retry} />
      </div>
    );
  }

  if (!query.data) return null;
  const { data, source } = query.data;
  if (isEmpty?.(data)) return <>{empty}</>;
  return <>{children(data, source)}</>;
}
