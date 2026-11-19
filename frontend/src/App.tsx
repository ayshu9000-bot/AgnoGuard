import { lazy, Suspense } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { shouldRetry } from '@/api/errors';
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

const queryClient = new QueryClient({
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
          <BrowserRouter>
            <Routes>
              <Route element={<AppShell />}>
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
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
