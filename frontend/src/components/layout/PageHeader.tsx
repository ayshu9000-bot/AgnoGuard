import type { ReactNode } from 'react';
import { Space, Typography } from 'antd';

interface PageHeaderProps {
  title: string;
  description?: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
}

export function PageHeader({ title, description, badge, actions }: PageHeaderProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4 pb-1">
      <div className="min-w-0">
        <Space align="center" wrap size="small">
          <Typography.Title
            level={3}
            className="font-display"
            style={{
              margin: 0,
              fontFamily: "'Plus Jakarta Sans', Inter, system-ui, sans-serif",
              fontSize: 24,
              fontWeight: 700,
              letterSpacing: '-0.025em',
              color: 'hsl(var(--foreground))',
            }}
          >
            {title}
          </Typography.Title>
          {badge}
        </Space>
        {description ? (
          <Typography.Paragraph
            type="secondary"
            style={{ margin: '4px 0 0', maxWidth: 680, fontSize: 13.5, lineHeight: 1.5 }}
          >
            {description}
          </Typography.Paragraph>
        ) : null}
      </div>
      {actions ? <Space size="small" wrap>{actions}</Space> : null}
    </div>
  );
}
