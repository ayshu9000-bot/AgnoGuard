import { useState } from 'react';
import { KeyRound, LogOut, Moon, Sun, UserRound } from 'lucide-react';
import { useCurrentUser, useLogout } from '@/api/queries';
import { ChangePasswordDialog } from '@/features/auth/ChangePasswordDialog';
import { describeError } from '@/api/errors';
import { env } from '@/config/env';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Tooltip } from '@/components/ui/tooltip';
import { useTheme } from '@/state/theme';

export function TopBar() {
  return (
    <header className="flex h-14 shrink-0 items-center justify-end gap-1.5 border-b bg-card px-4">
      <ThemeToggle />
      <div className="mx-1 h-6 w-px bg-border" aria-hidden />
      <UserMenu />
    </header>
  );
}

function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const next = theme === 'dark' ? 'light' : 'dark';
  return (
    <Tooltip content={`${next === 'dark' ? 'Dark' : 'Light'} theme`}>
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
          aria-label="Account"
          className="flex items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
            {initials ?? <UserRound className="h-4 w-4" aria-hidden />}
          </span>
          <span className="hidden max-w-[140px] truncate text-sm font-medium lg:inline">{user?.displayName ?? (query.isPending ? '…' : 'Signed out')}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64">
        {user ? (
          <div className="space-y-3">
            <div>
              <div className="font-medium">{user.displayName}</div>
              {user.email && <div className="text-xs text-muted-foreground">{user.email}</div>}
              <div className="mt-1 text-xs capitalize text-muted-foreground">{user.roles.join(', ')}</div>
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
          <p className="text-sm text-muted-foreground">{query.isError ? describeError(query.error).message : 'Loading…'}</p>
        )}
      </PopoverContent>
      <ChangePasswordDialog open={changing} onOpenChange={setChanging} />
    </Popover>
  );
}
