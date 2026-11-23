import { NavLink } from 'react-router-dom';
import { ChevronsLeft, ChevronsRight } from 'lucide-react';
import { useRole } from '@/api/queries';
import { Button } from '@/components/ui/button';
import { Tooltip } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
import { Logo } from './Logo';
import { NAV_GROUPS, NAV_ITEMS, type NavItem } from './navigation';

interface SidebarProps {
  collapsed: boolean;
  canToggle: boolean;
  onToggle: () => void;
}

export function Sidebar({ collapsed, canToggle, onToggle }: SidebarProps) {
  const isAdmin = useRole() === 'admin';
  const visible = NAV_ITEMS.filter((i) => !i.adminOnly || isAdmin);
  return (
    <aside
      aria-label="Primary navigation"
      className={cn(
        'flex shrink-0 flex-col border-r bg-sidebar transition-[width] duration-200 ease-out',
        collapsed ? 'w-16' : 'w-60',
      )}
    >
      <div className={cn('flex h-14 items-center gap-2.5 border-b', collapsed ? 'justify-center px-0' : 'px-4')}>
        <Logo className="shrink-0" />
        {!collapsed && (
          <div className="min-w-0 leading-tight">
            <div className="text-sm font-semibold tracking-tight">AgnoGuard</div>
            <div className="truncate text-[11px] text-muted-foreground">Engineering Command Center</div>
          </div>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto p-2">
        {NAV_GROUPS.map((group, index) => (
          <div key={group.id}>
            {index > 0 && <div className="my-2 border-t" />}
            {!collapsed && <SectionLabel>{group.label}</SectionLabel>}
            <ul className="space-y-0.5">
              {visible.filter((i) => i.group === group.id).map((item) => (
                <li key={item.path}>
                  <SidebarLink item={item} collapsed={collapsed} />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      {canToggle && (
        <div className="border-t p-2">
          <Button
            variant="ghost"
            size="sm"
            className={cn('w-full', collapsed ? 'justify-center px-0' : 'justify-start')}
            onClick={onToggle}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-expanded={!collapsed}
          >
            {collapsed ? (
              <ChevronsRight />
            ) : (
              <>
                <ChevronsLeft />
                Collapse
              </>
            )}
          </Button>
        </div>
      )}
    </aside>
  );
}

function SectionLabel({ children }: { children: string }) {
  return (
    <div className="px-2.5 pb-1.5 pt-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{children}</div>
  );
}

function SidebarLink({ item, collapsed }: { item: NavItem; collapsed: boolean }) {
  const Icon = item.icon;
  const link = (
    <NavLink
      to={item.path}
      end={item.path === '/'}
      className={({ isActive }) =>
        cn(
          'flex h-9 items-center gap-3 rounded-md text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          collapsed ? 'justify-center' : 'px-2.5',
          isActive ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground',
        )
      }
    >
      <Icon className="h-4 w-4 shrink-0" aria-hidden />
      {collapsed ? (
        <span className="sr-only">{item.label}</span>
      ) : (
        <>
          <span className="flex-1 truncate">{item.label}</span>
          {item.status === 'planned' && (
            <span className="rounded border px-1.5 py-px text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
              Soon
            </span>
          )}
        </>
      )}
    </NavLink>
  );

  if (!collapsed) return link;
  return (
    <Tooltip side="right" content={item.status === 'planned' ? `${item.label} — not yet available` : item.label}>
      {link}
    </Tooltip>
  );
}
