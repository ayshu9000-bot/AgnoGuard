import { Badge, Button, Input, Progress, Select, Switch, Tag, Tooltip, type TagProps } from 'antd';
import { statusTagColor } from '@/theme/antdTheme';

export { Badge, Button, Input, Progress, Select, Switch, Tag, Tooltip };

export interface StatusTagProps extends Omit<TagProps, 'color'> {
  status?: string | null;
  label?: string;
}

/** Semantic Ant Design Tag mapped to standardized AgnoGuard status colors. */
export function StatusTag({ status, label, children, ...rest }: StatusTagProps) {
  return (
    <Tag color={statusTagColor(status)} {...rest}>
      {children ?? label ?? status ?? '—'}
    </Tag>
  );
}
