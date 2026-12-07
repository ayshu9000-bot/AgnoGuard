import type { ReactNode } from 'react';
import { ScrollPanel } from 'primereact/scrollpanel';
import { Tag, type TagProps } from 'primereact/tag';
import { Toolbar } from 'primereact/toolbar';
import { cn } from '@/lib/utils';

export type PrimeSeverity = TagProps['severity'];

/** Standard status tag using PrimeReact Tag with consistent compact sizing. */
export function PrimeStatusTag({
  value,
  severity = 'secondary',
  icon,
  className,
}: {
  value: string;
  severity?: PrimeSeverity;
  icon?: string;
  className?: string;
}) {
  return <Tag value={value} severity={severity} icon={icon} className={cn('text-[11px] font-medium', className)} />;
}

/** Controlled scrollable region using PrimeReact ScrollPanel. */
export function PrimeScrollArea({
  children,
  className,
  style,
}: {
  children: ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return (
    <ScrollPanel className={cn('w-full', className)} style={style}>
      {children}
    </ScrollPanel>
  );
}

/** Consistent enterprise page toolbar using PrimeReact Toolbar. */
export function PrimePageToolbar({
  left,
  right,
  className,
}: {
  left: ReactNode;
  right?: ReactNode;
  className?: string;
}) {
  return (
    <Toolbar
      start={left}
      end={right}
      className={cn('border-x-0 border-t-0 rounded-none bg-card px-4 py-2.5', className)}
    />
  );
}
