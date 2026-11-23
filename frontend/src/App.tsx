import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom';
import { ApiError, shouldRetry } from '@/api/errors';
import { queryKeys } from '@/api/queries';
import { AuthGate } from '@/features/auth/AuthGate';
import { UsersPage } from '@/features/users/UsersPage';
import { AppShell } from '@/components/layout/AppShell';
import { buttonVariants } from '@/components/ui/button';
import { TooltipProvider } from '@/components/ui/tooltip';
import { HomePage } from '@/features/home/HomePage';
import { ProductDetailPage } from '@/features/products/ProductDetailPage';
import { ProductsPage } from '@/features/products/ProductsPage';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { TestRunPage } from '@/features/testing/TestRunPage';
import { ThemeProvider } from '@/state/theme';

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

export function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delayDuration={250}>
          <AuthGate>
            <BrowserRouter>
              <Routes>
                <Route element={<AppShell />}>
                  <Route index element={<HomePage />} />
                  <Route path="products" element={<ProductsPage />} />
                  <Route path="products/:productId" element={<ProductDetailPage />} />
                  <Route path="runs/:runId" element={<TestRunPage />} />
                  <Route path="admin/users" element={<UsersPage />} />
                  <Route path="settings" element={<SettingsPage />} />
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

function NotFoundPage() {
  return (
    <div className="mx-auto max-w-xl p-10 text-center">
      <h1 className="text-lg font-semibold">Page not found</h1>
      <Link to="/" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-4' })}>
        Home
      </Link>
    </div>
  );
}
