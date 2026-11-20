import type { ReactNode } from 'react';
import { useCanEdit } from '@/api/queries';

/** Renders its children for testers and admins only. Viewers just read (the backend refuses them anyway). */
export function EditOnly({ children }: { children: ReactNode }) {
  return useCanEdit() ? <>{children}</> : null;
}
