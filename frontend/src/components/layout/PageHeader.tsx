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
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <Space align="center" wrap size="small">
          <Typography.Title level={4} style={{ margin: 0 }}>
            {title}
          </Typography.Title>
          {badge}
        </Space>
        {description ? (
          <Typography.Paragraph type="secondary" style={{ margin: '4px 0 0', maxWidth: 672 }}>
            {description}
          </Typography.Paragraph>
        ) : null}
      </div>
      {actions ? <Space size="small">{actions}</Space> : null}
    </div>
  );
}
