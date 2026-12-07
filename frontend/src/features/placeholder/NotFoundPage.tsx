import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';

export function NotFoundPage() {
  return (
    <div className="flex min-h-[70vh] items-center justify-center p-6">
      <div className="glass-panel max-w-md rounded-2xl border border-border/80 p-8 text-center shadow-pop">
        <div className="antigravity-gradient-text font-display text-5xl font-bold tracking-tight">404</div>
        <h1 className="mt-2 font-display text-lg font-semibold tracking-tight text-foreground">Page not found</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          The workspace route you requested does not exist or has been moved.
        </p>
        <Link to="/" className={buttonVariants({ variant: 'primary', size: 'sm', className: 'mt-5 gap-1.5' })}>
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Overview
        </Link>
      </div>
    </div>
  );
}
