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
      <span className="px-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted-foreground/80">
        {group.label}
      </span>
    ),
    children: visible
      .filter((i) => i.group === group.id)
      .map((item) => {
        const Icon = item.icon;
        return {
          key: item.path,
          icon: <Icon className="h-4 w-4" />,
          label: <span className="text-[13px] font-medium">{item.label}</span>,
        };
      }),
  }));

  return (
    <Sider
      width={244}
      collapsedWidth={64}
      collapsed={collapsed}
      theme="light"
      className="border-r border-border/80 bg-sidebar transition-all duration-150"
      style={{ display: 'flex', flexDirection: 'column', background: 'hsl(var(--sidebar))' }}
    >
      <div className="flex h-full flex-col bg-sidebar">
        <div
          className={cn(
            'flex h-14 shrink-0 items-center gap-2.5 border-b border-border/80',
            collapsed ? 'justify-center px-0' : 'px-4',
          )}
        >
          <Logo className="shrink-0" />
          {!collapsed && (
            <div className="min-w-0 leading-tight">
              <div className="font-display text-[15px] font-semibold tracking-tight text-foreground">
                Agno<span className="antigravity-gradient-text">Guard</span>
              </div>
              <div className="text-[10px] font-medium uppercase tracking-[0.06em] text-muted-foreground">
                Assurance Platform
              </div>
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
