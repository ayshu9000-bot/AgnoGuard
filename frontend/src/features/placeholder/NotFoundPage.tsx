import { Link } from 'react-router-dom';
import { buttonVariants } from '@/components/ui/button';

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-xl p-10 text-center">
      <h1 className="text-lg font-semibold">Page not found</h1>
      <Link to="/" className={buttonVariants({ variant: 'outline', size: 'sm', className: 'mt-4' })}>
        Overview
      </Link>
    </div>
  );
}
