import { Button, Layout, Menu, type MenuProps } from 'antd';
import { useLocation, useNavigate } from 'react-router-dom';
import { ChevronsLeft, ChevronsRight } from 'lucide-react';
import { useRole } from '@/api/queries';
import { cn } from '@/lib/utils';
import { Logo } from './Logo';
import { NAV_GROUPS, NAV_ITEMS } from './navigation';

const { Sider } = Layout;

interface SidebarProps {
  collapsed: boolean;
  canToggle: boolean;
  onToggle: () => void;
}

export function Sidebar({ collapsed, canToggle, onToggle }: SidebarProps) {
  const isAdmin = useRole() === 'admin';
  const location = useLocation();
  const navigate = useNavigate();

  const visible = NAV_ITEMS.filter((i) => !i.adminOnly || isAdmin);
  const activeItem =
    visible
      .filter((i) => (i.path === '/' ? location.pathname === '/' : location.pathname.startsWith(i.path)))
      .sort((a, b) => b.path.length - a.path.length)[0]?.path ?? '/';

  const menuItems: MenuProps['items'] = NAV_GROUPS.map((group) => ({
    key: group.id,
    type: 'group',
    label: collapsed ? undefined : (
      <span className="text-[11px] font-medium uppercase tracking-wider">{group.label}</span>
    ),
    children: visible
      .filter((i) => i.group === group.id)
      .map((item) => {
        const Icon = item.icon;
        return {
          key: item.path,
          icon: <Icon className="h-4 w-4" />,
          label: item.label,
        };
      }),
  }));

  return (
    <Sider
      width={240}
      collapsedWidth={64}
      collapsed={collapsed}
      theme="light"
      className="border-r border-border"
      style={{ display: 'flex', flexDirection: 'column' }}
    >
      <div className="flex h-full flex-col">
        <div className={cn('flex h-14 shrink-0 items-center gap-2.5 border-b border-border', collapsed ? 'justify-center px-0' : 'px-4')}>
          <Logo className="shrink-0" />
          {!collapsed && (
            <div className="min-w-0 leading-tight">
              <div className="text-sm font-semibold tracking-tight">AgnoGuard</div>
              <div className="truncate text-[11px] text-muted-foreground">Engineering Command Center</div>
            </div>
          )}
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto py-2">
          <Menu
            mode="inline"
            selectedKeys={[activeItem]}
            items={menuItems}
            onClick={({ key }) => navigate(key)}
            style={{ borderInlineEnd: 'none', background: 'transparent' }}
          />
        </div>

        {canToggle && (
          <div className="shrink-0 border-t border-border p-2">
            <Button
              type="text"
              block
              onClick={onToggle}
              icon={collapsed ? <ChevronsRight className="h-4 w-4" /> : <ChevronsLeft className="h-4 w-4" />}
              aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {!collapsed && 'Collapse'}
            </Button>
          </div>
        )}
      </div>
    </Sider>
  );
}
