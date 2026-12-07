import { Badge, Button, Input, Progress, Select, Switch, Tag, Tooltip, type TagProps } from 'antd';
import { statusTagColor } from '@/theme/antdTheme';

export { Badge, Button, Input, Progress, Select, Switch, Tag, Tooltip };

export interface StatusTagProps extends Omit<TagProps, 'color'> {
  status?: string | null;
  label?: string;
}

/** Semantic Ant Design Tag mapped to standardized AgnoGuard status colors. */
export function StatusTag({ status, label, children, className, ...rest }: StatusTagProps) {
  const s = (status ?? '').trim().toLowerCase();
  const isLive = s === 'running' || s === 'queued' || s === 'building' || s === 'live';
  return (
    <Tag
      color={statusTagColor(status)}
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium leading-none ${className ?? ''}`}
      {...rest}
    >
      {isLive && (
        <span className="relative flex h-1.5 w-1.5">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-current opacity-75" />
          <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-current" />
        </span>
      )}
      {children ?? label ?? status ?? '—'}
    </Tag>
  );
}
