import { useState } from 'react';
import { Avatar, Breadcrumb, Button, Dropdown, Empty, Layout, Popover, Select, Space, Tag, Tooltip, type MenuProps } from 'antd';
import { useLocation, useNavigate } from 'react-router-dom';
import { Bell, Home, KeyRound, LogOut, Moon, Sun, Terminal, User } from 'lucide-react';
import { useCurrentUser, useLogout, useProducts } from '@/api/queries';
import { env } from '@/config/env';
import { ChangePasswordDialog } from '@/features/auth/ChangePasswordDialog';
import { useTheme } from '@/state/theme';
import { useWorkspaceStore } from '@/state/workspace';
import { BackendLogsDrawer } from './BackendLogsDrawer';
import { NAV_ITEMS } from './navigation';

const { Header } = Layout;

export function TopBar() {
  const user = useCurrentUser();
  const location = useLocation();
  const navigate = useNavigate();
  const [logsOpen, setLogsOpen] = useState(false);
  const organization = user.data?.data.organizationName ?? 'Workspace';

  const path = location.pathname;
  const matched = NAV_ITEMS.filter((i) => (i.path === '/' ? path === '/' : path.startsWith(i.path))).sort(
    (a, b) => b.path.length - a.path.length,
  )[0];

  const breadcrumbItems = [
    {
      title: (
        <a onClick={() => navigate('/')}>
          <Home className="inline h-3.5 w-3.5" />
        </a>
      ),
    },
    { title: <a onClick={() => navigate('/')}>{organization}</a> },
    ...(matched && matched.path !== '/' ? [{ title: <a onClick={() => navigate(matched.path)}>{matched.label}</a> }] : []),
    ...(path.startsWith('/products/') ? [{ title: 'Product Detail' }] : []),
    ...(path.startsWith('/runs/') ? [{ title: 'Run Detail' }] : []),
  ];

  return (
    <Header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border px-4">
      <Space size="middle" className="min-w-0">
        <Breadcrumb items={breadcrumbItems} className="hidden text-xs sm:block" />
        <ProductSelector />
      </Space>
      <Space size="small">
        <ConnectionIndicator />
        <Tooltip title="Live Backend Logs">
          <Button
            type={logsOpen ? 'primary' : 'text'}
            ghost={logsOpen}
            size="small"
            icon={<Terminal className="h-4 w-4" />}
            onClick={() => setLogsOpen((v) => !v)}
            aria-label="Toggle backend logs"
          >
            <span className="hidden lg:inline">Logs</span>
          </Button>
        </Tooltip>
        <NotificationsMenu />
        <ThemeToggle />
        <div className="mx-1 h-5 w-px bg-border" aria-hidden />
        <UserMenu />
      </Space>
      <BackendLogsDrawer open={logsOpen} onHide={() => setLogsOpen(false)} />
    </Header>
  );
}

function ProductSelector() {
  const query = useProducts();
  const { selectedProductId, setSelectedProductId } = useWorkspaceStore();
  const products = query.data?.data ?? [];

  const options = [
    { label: 'All products', value: '' },
    ...products.map((p) => ({ label: `${p.name} (${p.environment})`, value: p.id })),
  ];

  return (
    <Select
      value={selectedProductId ?? ''}
      options={options}
      onChange={(v) => setSelectedProductId(v || null)}
      showSearch={products.length > 5}
      optionFilterProp="label"
      disabled={query.isPending}
      size="small"
      style={{ width: 210 }}
      aria-label="Select product"
    />
  );
}

function ConnectionIndicator() {
  const state = env.apiBaseUrl ? 'live' : env.sampleDataEnabled ? 'sample' : 'none';
  const meta = {
    live: { label: 'API connected', color: 'success', tip: `Connected to ${env.apiBaseUrl}` },
    sample: { label: 'Sample data', color: 'warning', tip: 'Development mode: no backend configured.' },
    none: { label: 'Not connected', color: 'default', tip: 'No backend configured.' },
  }[state];

  return (
    <Tooltip title={meta.tip}>
      <Tag color={meta.color} className="hidden md:inline-flex items-center">
        {meta.label}
      </Tag>
    </Tooltip>
  );
}

function NotificationsMenu() {
  return (
    <Popover
      trigger="click"
      placement="bottomRight"
      title="Notifications"
      content={
        <div className="w-72 py-2">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="Approval requests, failed assessments, and critical findings will appear here."
          />
        </div>
      }
    >
      <Tooltip title="Notifications">
        <Button type="text" size="small" icon={<Bell className="h-4 w-4" />} aria-label="Notifications" />
      </Tooltip>
    </Popover>
  );
}

function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const next = theme === 'dark' ? 'light' : 'dark';
  return (
    <Tooltip title={`Switch to ${next} theme`}>
      <Button
        type="text"
        size="small"
        onClick={toggleTheme}
        icon={theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        aria-label={`Switch to ${next} theme`}
      />
    </Tooltip>
  );
}

function UserMenu() {
  const query = useCurrentUser();
  const logout = useLogout();
  const [changing, setChanging] = useState(false);
  const user = query.data?.data;

  const initials = user
    ? user.displayName
        .split(/\s+/)
        .map((part) => part[0])
        .join('')
        .slice(0, 2)
        .toUpperCase()
    : undefined;

  const items: MenuProps['items'] = user
    ? [
        {
          key: 'profile',
          disabled: true,
          label: (
            <div>
              <div className="font-medium text-foreground">{user.displayName}</div>
              {user.email && <div className="text-xs text-muted-foreground">{user.email}</div>}
              <div className="mt-1 flex flex-wrap gap-1">
                {user.roles.map((r) => (
                  <Tag key={r} className="text-[11px] capitalize">
                    {r}
                  </Tag>
                ))}
              </div>
            </div>
          ),
        },
        ...(env.apiBaseUrl
          ? [
              { type: 'divider' as const },
              {
                key: 'password',
                icon: <KeyRound className="h-3.5 w-3.5" />,
                label: 'Change Password',
                onClick: () => setChanging(true),
              },
              {
                key: 'logout',
                icon: <LogOut className="h-3.5 w-3.5" />,
                label: 'Sign out',
                danger: true,
                onClick: () => logout.mutate(undefined),
              },
            ]
          : []),
      ]
    : [{ key: 'none', disabled: true, label: query.isPending ? 'Loading…' : 'Not signed in' }];

  return (
    <>
      <Dropdown menu={{ items }} trigger={['click']} placement="bottomRight">
        <button
          type="button"
          aria-label="User profile"
          className="flex items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60 focus-visible:outline-none"
        >
          <Avatar size={28} icon={!initials ? <User className="h-3.5 w-3.5" /> : undefined}>
            {initials}
          </Avatar>
          <span className="hidden max-w-[140px] truncate text-sm font-medium lg:inline">
            {user?.displayName ?? (query.isPending ? 'Loading…' : 'Not signed in')}
          </span>
        </button>
      </Dropdown>
      <ChangePasswordDialog open={changing} onOpenChange={setChanging} />
    </>
  );
}
