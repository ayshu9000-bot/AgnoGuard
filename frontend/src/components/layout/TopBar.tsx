import { useState } from 'react';
import { Bell, Boxes, Check, ChevronDown, KeyRound, LogOut, Moon, Sun, UserRound } from 'lucide-react';
import { useCurrentUser, useLogout, useProducts } from '@/api/queries';
import { ChangePasswordDialog } from '@/features/auth/ChangePasswordDialog';
import { describeError } from '@/api/errors';
import { env } from '@/config/env';
import { Button } from '@/components/ui/button';
import { EmptyState, ErrorState, Spinner } from '@/components/ui/feedback';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Tooltip } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
import { useTheme } from '@/state/theme';
import { useWorkspaceStore } from '@/state/workspace';

export function TopBar() {
  const user = useCurrentUser();
  const organization = user.data?.data.organizationName ?? 'Workspace';

  return (
    <header className="flex h-14 shrink-0 items-center gap-3 border-b bg-card px-4">
      <div className="flex min-w-0 items-center gap-2 text-sm">
        <span className="hidden max-w-[180px] truncate font-medium text-muted-foreground sm:inline">{organization}</span>
        <span className="hidden text-muted-foreground/50 sm:inline" aria-hidden>
          /
        </span>
        <ProductSelector />
      </div>
      <div className="ml-auto flex items-center gap-1.5">
        <ConnectionIndicator />
        <NotificationsMenu />
        <ThemeToggle />
        <div className="mx-1 h-6 w-px bg-border" aria-hidden />
        <UserMenu />
      </div>
    </header>
  );
}

function ProductSelector() {
  const query = useProducts();
  const { selectedProductId, setSelectedProductId } = useWorkspaceStore();
  const [open, setOpen] = useState(false);
  const products = query.data?.data ?? [];
  const selected = products.find((p) => p.id === selectedProductId);

  const choose = (id: string | null) => {
    setSelectedProductId(id);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex h-8 min-w-0 items-center gap-2 rounded-md border bg-card px-2.5 text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label="Select product"
        >
          <Boxes className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
          <span className="max-w-[220px] truncate">{selected?.name ?? 'All products'}</span>
          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-1">
        <div className="px-2 py-1.5 text-xs font-medium text-muted-foreground">Scope the workspace to a product</div>
        {query.isPending ? (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        ) : query.isError ? (
          <div className="p-1">
            <ErrorState error={query.error} compact />
          </div>
        ) : (
          <ul role="listbox" aria-label="Products">
            <ProductOption label="All products" active={!selectedProductId} onSelect={() => choose(null)} />
            {products.map((p) => (
              <ProductOption
                key={p.id}
                label={p.name}
                hint={p.environment}
                active={p.id === selectedProductId}
                onSelect={() => choose(p.id)}
              />
            ))}
            {products.length === 0 && <li className="px-2 py-2 text-xs text-muted-foreground">No products registered yet.</li>}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}

function ProductOption({ label, hint, active, onSelect }: { label: string; hint?: string; active: boolean; onSelect: () => void }) {
  return (
    <li role="option" aria-selected={active}>
      <button
        type="button"
        onClick={onSelect}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
      >
        <Check className={cn('h-3.5 w-3.5 shrink-0 text-primary', !active && 'invisible')} aria-hidden />
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {hint && <span className="shrink-0 text-xs text-muted-foreground">{hint}</span>}
      </button>
    </li>
  );
}

function ConnectionIndicator() {
  const state = env.apiBaseUrl ? 'live' : env.sampleDataEnabled ? 'sample' : 'none';
  const meta = {
    live: { label: 'API connected', dot: 'bg-success', tip: `Connected to ${env.apiBaseUrl}` },
    sample: {
      label: 'Sample data',
      dot: 'bg-warning',
      tip: 'Development mode: no backend configured. Sample data and simulations are clearly labelled.',
    },
    none: { label: 'Not connected', dot: 'bg-muted-foreground/60', tip: 'No backend configured. Set VITE_API_BASE_URL.' },
  }[state];

  return (
    <Tooltip content={meta.tip}>
      <span className="hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium text-muted-foreground md:inline-flex">
        <span className={cn('h-1.5 w-1.5 rounded-full', meta.dot)} aria-hidden />
        {meta.label}
      </span>
    </Tooltip>
  );
}

function NotificationsMenu() {
  return (
    <Popover>
      <Tooltip content="Notifications">
        <PopoverTrigger asChild>
          <Button variant="ghost" size="icon" aria-label="Notifications">
            <Bell />
          </Button>
        </PopoverTrigger>
      </Tooltip>
      <PopoverContent align="end" className="w-80 p-0">
        <div className="border-b px-4 py-2.5 text-sm font-semibold">Notifications</div>
        <EmptyState
          icon={Bell}
          title="Notification feed not connected"
          description="Approval requests, failed assessments and critical findings will appear here once the AgnoGuard notifications API is available."
          className="py-8"
        />
      </PopoverContent>
    </Popover>
  );
}

function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const next = theme === 'dark' ? 'light' : 'dark';
  return (
    <Tooltip content={`Switch to ${next} theme`}>
      <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={`Switch to ${next} theme`}>
        {theme === 'dark' ? <Sun /> : <Moon />}
      </Button>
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
    : null;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="User profile"
          className="flex items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
            {initials ?? <UserRound className="h-4 w-4" aria-hidden />}
          </span>
          <span className="hidden max-w-[140px] truncate text-sm font-medium lg:inline">
            {user?.displayName ?? (query.isPending ? 'Loading…' : 'Not signed in')}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72">
        {user ? (
          <div className="space-y-3">
            <div>
              <div className="font-medium">{user.displayName}</div>
              {user.email && <div className="text-xs text-muted-foreground">{user.email}</div>}
              <div className="mt-1.5 flex flex-wrap gap-1">
                {user.roles.map((r) => (
                  <span key={r} className="rounded border bg-muted px-1.5 py-0.5 text-[11px] capitalize">
                    {r}
                  </span>
                ))}
              </div>
            </div>
            {env.apiBaseUrl && (
              <div className="flex gap-2 border-t pt-3">
                <Button variant="outline" size="sm" onClick={() => setChanging(true)}>
                  <KeyRound /> Password
                </Button>
                <Button variant="outline" size="sm" onClick={() => logout.mutate(undefined)} disabled={logout.isPending}>
                  <LogOut /> Sign out
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="text-sm">
            <div className="font-medium">Not signed in</div>
            <p className="mt-1 text-xs text-muted-foreground">
              {query.isError ? describeError(query.error).message : 'Loading profile…'}
            </p>
          </div>
        )}
      </PopoverContent>
      <ChangePasswordDialog open={changing} onOpenChange={setChanging} />
    </Popover>
  );
}
