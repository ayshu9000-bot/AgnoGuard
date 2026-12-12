import { lazy, Suspense, type ReactNode } from 'react';
import { PrimeReactProvider } from 'primereact/api';
import { ConfirmDialog } from 'primereact/confirmdialog';
import { App as AntApp, ConfigProvider, Spin } from 'antd';
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { ApiError, shouldRetry } from '@/api/errors';
import { queryKeys } from '@/api/queries';
import { AuthGate } from '@/features/auth/AuthGate';
import { AuditLogPage } from '@/features/audit/AuditLogPage';
import { UsersPage } from '@/features/users/UsersPage';
import { AppShell } from '@/components/layout/AppShell';
import { TooltipProvider } from '@/components/ui/tooltip';
import { OverviewPage } from '@/features/overview/OverviewPage';
import { NotFoundPage } from '@/features/placeholder/NotFoundPage';
import { ReportsPage } from '@/features/reports/ReportsPage';
import { RunsPage } from '@/features/testing/RunsPage';
import { ProductDetailPage } from '@/features/products/ProductDetailPage';
import { ProductsPage } from '@/features/products/ProductsPage';
import { SettingsPage } from '@/features/settings/SettingsPage';
import { TestRunPage } from '@/features/testing/TestRunPage';
import { ThemeProvider, useTheme } from '@/state/theme';
import { AppToastProvider } from '@/state/toast';
import { getAntdTheme } from '@/theme/antdTheme';

const AgentStudioPage = lazy(() =>
  import('@/features/agent-studio/AgentStudioPage').then((m) => ({ default: m.AgentStudioPage })),
);

const AgentCommandCenterPage = lazy(() =>
  import('@/features/agent-command-center/AgentCommandCenterPage').then((m) => ({ default: m.AgentCommandCenterPage })),
);

const OrganizationsPage = lazy(() =>
  import('@/features/organizations/OrganizationsPage').then((m) => ({ default: m.OrganizationsPage })),
);

const ReleasePage = lazy(() =>
  import('@/features/release/ReleasePage').then((m) => ({ default: m.ReleasePage })),
);

const WorkbenchPage = lazy(() =>
  import('@/features/workbench/WorkbenchPage').then((m) => ({ default: m.WorkbenchPage })),
);

const pageFallback = (
  <div className="flex h-full items-center justify-center py-16">
    <Spin tip="Loading workspace..." />
  </div>
);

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

function AntdConfigRoot({ children }: { children: ReactNode }) {
  const { theme } = useTheme();
  return (
    <ConfigProvider theme={getAntdTheme(theme)}>
      <AntApp className="h-full">{children}</AntApp>
    </ConfigProvider>
  );
}

export function App() {
  return (
    <PrimeReactProvider value={{ ripple: false }}>
      <ThemeProvider>
        <AntdConfigRoot>
          <QueryClientProvider client={queryClient}>
            <AppToastProvider>
              <ConfirmDialog />
              <TooltipProvider delayDuration={250}>
                <AuthGate>
                  <BrowserRouter>
                    <Routes>
                      <Route element={<AppShell />}>
                        <Route path="admin/users" element={<UsersPage />} />
                        <Route path="audit-log" element={<AuditLogPage />} />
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
                        <Route
                          path="agent-command-center"
                          element={
                            <Suspense fallback={pageFallback}>
                              <AgentCommandCenterPage />
                            </Suspense>
                          }
                        />
                        <Route
                          path="organizations"
                          element={
                            <Suspense fallback={pageFallback}>
                              <OrganizationsPage />
                            </Suspense>
                          }
                        />
                        <Route
                          path="agents"
                          element={
                            <Suspense fallback={pageFallback}>
                              <AgentCommandCenterPage />
                            </Suspense>
                          }
                        />
                        <Route path="testing" element={<RunsPage kind="testing" />} />
                        <Route path="security" element={<RunsPage kind="security" />} />
                        <Route
                          path="workbench"
                          element={
                            <Suspense fallback={pageFallback}>
                              <WorkbenchPage />
                            </Suspense>
                          }
                        />
                        <Route path="deployment" element={<RunsPage kind="deployment" />} />
                        <Route
                          path="release"
                          element={
                            <Suspense fallback={pageFallback}>
                              <ReleasePage />
                            </Suspense>
                          }
                        />
                        <Route path="reports" element={<ReportsPage />} />
                        <Route path="*" element={<NotFoundPage />} />
                      </Route>
                    </Routes>
                  </BrowserRouter>
                </AuthGate>
              </TooltipProvider>
            </AppToastProvider>
          </QueryClientProvider>
        </AntdConfigRoot>
      </ThemeProvider>
    </PrimeReactProvider>
  );
}
