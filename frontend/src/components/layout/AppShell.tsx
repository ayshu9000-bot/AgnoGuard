import { Outlet, useLocation } from 'react-router-dom';
import { useLocalStorageState, useMediaQuery } from '@/lib/hooks';
import { ErrorBoundary } from './ErrorBoundary';
import { Sidebar } from './Sidebar';
import { TopBar } from './TopBar';

export function AppShell() {
  const location = useLocation();
  const [collapsedPreference, setCollapsed] = useLocalStorageState('agnoguard.sidebar.collapsed', false);
  // Tablet widths always use the compact rail to leave room for the workspace.
  const isNarrow = useMediaQuery('(max-width: 1023px)');
  const collapsed = isNarrow || collapsedPreference;

  return (
    <div className="flex h-full overflow-hidden bg-background">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-[70] focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:shadow-pop"
      >
        Skip to content
      </a>
      <Sidebar collapsed={collapsed} canToggle={!isNarrow} onToggle={() => setCollapsed((c) => !c)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main id="main" className="min-h-0 flex-1 overflow-y-auto">
          <ErrorBoundary key={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
