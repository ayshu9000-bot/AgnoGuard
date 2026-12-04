import { RefreshCw } from 'lucide-react';
import { useRuntime } from '@/api/queries';

/** Shown when a fix was saved to disk after AgnoGuard started: the old code is still running until it restarts. */
export function RestartBanner() {
  const runtime = useRuntime();
  if (!runtime.data?.restartNeeded) return null;
  return (
    <div role="status" className="flex shrink-0 flex-wrap items-center gap-2 border-b border-warning/40 bg-warning/10 px-4 py-2 text-xs">
      <RefreshCw className="h-3.5 w-3.5 text-warning" aria-hidden />
      <span className="font-medium">AgnoGuard was updated, but it is still running the old version.</span>
      <span className="text-muted-foreground">Close the AgnoGuard windows, run <span className="font-mono">start-agnoguard</span> again, then refresh this page.</span>
    </div>
  );
}
