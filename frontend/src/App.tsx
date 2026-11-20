import { lazy, Suspense } from 'react';
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { ApiError, shouldRetry } from '@/api/errors';
import { queryKeys } from '@/api/queries';
import { AuthGate } from '@/features/auth/AuthGate';
import { UsersPage } from '@/features/users/UsersPage';
import { AppShell } from '@/components/layout/AppShell';
import { NAV_ITEMS } from '@/components/layout/navigation';
import { Spinner } from '@/components/ui/feedback';
import { TooltipProvider } from '@/components/ui/tooltip';
import { OverviewPage } from '@/features/overview/OverviewPage';
import { ComingSoonPage, NotFoundPage } from '@/features/placeholder/ComingSoonPage';
import { ProductDetailPage } from '@/features/products/ProductDetailPage';
import { ProductsPage } from '@/features/products/ProductsPage';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { TestRunPage } from '@/features/testing/TestRunPage';
import { ThemeProvider } from '@/state/theme';

// Agent Studio pulls in the React Flow canvas; load it only when opened.
const AgentStudioPage = lazy(() =>
  import('@/features/agent-studio/AgentStudioPage').then((m) => ({ default: m.AgentStudioPage })),
);

const pageFallback = (
  <div className="flex h-full items-center justify-center">
    <Spinner label="Loading workspace" />
  </div>
);

/** A 401 anywhere means the session ended: re-check sign-in, which shows the sign-in screen. */
const onError = (error: unknown) => {
  if (error instanceof ApiError && error.status === 401) void queryClient.invalidateQueries({ queryKey: queryKeys.authStatus });
};

const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError }),
  mutationCache: new MutationCache({ onError }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: shouldRetry,
    },
  },
});

const plannedRoutes = NAV_ITEMS.filter((item) => item.status === 'planned');

export function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delayDuration={250}>
          <AuthGate>
          <BrowserRouter>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="admin/users" element={<UsersPage />} />
                <Route index element={<OverviewPage />} />
                <Route path="products" element={<ProductsPage />} />
                <Route path="products/:productId" element={<ProductDetailPage />} />
                <Route path="runs/:runId" element={<TestRunPage />} />
                <Route path="settings" element={<SettingsPage />} />
                <Route
                  path="agent-studio"
                  element={
                    <Suspense fallback={pageFallback}>
                      <AgentStudioPage />
                    </Suspense>
                  }
                />
                {plannedRoutes.map((item) => (
                  <Route key={item.path} path={item.path.slice(1)} element={<ComingSoonPage item={item} />} />
                ))}
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
          </AuthGate>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
