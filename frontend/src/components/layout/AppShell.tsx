import { useEffect } from 'react';
import { Layout } from 'antd';
import { Outlet, useLocation } from 'react-router-dom';
import { useLocalStorageState, useMediaQuery } from '@/lib/hooks';
import { AgnoAssistant } from '@/components/assistant/AgnoAssistant';
import { ErrorBoundary } from './ErrorBoundary';
import { NAV_ITEMS } from './navigation';
import { RestartBanner } from './RestartBanner';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';

const { Content } = Layout;

export function AppShell() {
  const location = useLocation();
  useEffect(() => {
    const path = location.pathname;
    const item = NAV_ITEMS.filter((i) => (i.path === '/' ? path === '/' : path.startsWith(i.path))).sort(
      (a, b) => b.path.length - a.path.length,
    )[0];
    const page = item?.label ?? (path.startsWith('/products/') ? 'Product' : path.startsWith('/runs/') ? 'Run' : null);
    document.title = page ? `${page} · AgnoGuard` : 'AgnoGuard';
  }, [location.pathname]);

  const [collapsedPreference, setCollapsed] = useLocalStorageState('agnoguard.sidebar.collapsed', false);
  const isNarrow = useMediaQuery('(max-width: 1023px)');
  const collapsed = isNarrow || collapsedPreference;

  return (
    <Layout className="h-full overflow-hidden">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-[70] focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:shadow-pop"
      >
        Skip to content
      </a>
      <Sidebar collapsed={collapsed} canToggle={!isNarrow} onToggle={() => setCollapsed((c) => !c)} />
      <Layout className="min-w-0 flex-1 flex-col overflow-hidden">
        <TopBar />
        <RestartBanner />
        <Content id="main" className="bg-antigravity-grid min-h-0 flex-1 overflow-y-auto">
          <ErrorBoundary key={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </Content>
      </Layout>
      <AgnoAssistant />
    </Layout>
  );
}
