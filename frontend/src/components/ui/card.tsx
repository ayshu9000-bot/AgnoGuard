import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { InfoTip } from './tooltip';

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('antigravity-card hover:border-border/90', className)} {...props} />;
}

interface CardHeaderProps {
  title: string;
  description?: ReactNode;
  info?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function CardHeader({ title, description, info, actions, className }: CardHeaderProps) {
  return (
    <div className={cn('flex items-start justify-between gap-4 border-b px-4 py-3', className)}>
      <div className="min-w-0">
        <div className="flex items-center gap-1.5">
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          {info ? <InfoTip label={title}>{info}</InfoTip> : null}
        </div>
        {description ? <p className="mt-0.5 text-xs text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function CardBody({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('p-4', className)} {...props} />;
}
