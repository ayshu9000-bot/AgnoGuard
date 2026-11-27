import type { ReactNode } from 'react';
import { Card, Popconfirm, Space, Statistic, Table, Tabs, Timeline, type PopconfirmProps, type StatisticProps, type TableProps, type TabsProps, type TimelineProps } from 'antd';
import { Search, RotateCcw } from 'lucide-react';
import { Button, Input, Select } from './small';

export interface StatCardProps {
  title: ReactNode;
  value: StatisticProps['value'];
  prefix?: ReactNode;
  suffix?: ReactNode;
  subtitle?: ReactNode;
  valueStyle?: React.CSSProperties;
  loading?: boolean;
}

export function StatCard({ title, value, prefix, suffix, subtitle, valueStyle, loading }: StatCardProps) {
  return (
    <Card size="small" loading={loading}>
      <Statistic title={title} value={value} prefix={prefix} suffix={suffix} valueStyle={valueStyle} />
      {subtitle ? <div className="mt-1 text-xs text-muted-foreground">{subtitle}</div> : null}
    </Card>
  );
}

export function DataTable<T extends object>({ pagination, size = 'small', ...props }: TableProps<T>) {
  return (
    <Table<T>
      size={size}
      scroll={{ x: 'max-content' }}
      pagination={
        pagination === false
          ? false
          : {
              pageSize: 10,
              showSizeChanger: true,
              hideOnSinglePage: true,
              ...pagination,
            }
      }
      {...props}
    />
  );
}

export interface FilterOption {
  label: string;
  value: string;
}

export interface SearchFilterConfig {
  key: string;
  placeholder: string;
  value: string;
  options: FilterOption[];
  onChange: (value: string) => void;
  width?: number;
}

export interface SearchFilterBarProps {
  searchValue: string;
  searchPlaceholder?: string;
  onSearchChange: (value: string) => void;
  filters?: SearchFilterConfig[];
  onReset?: () => void;
  showReset?: boolean;
  extra?: ReactNode;
}

export function SearchFilterBar({
  searchValue,
  searchPlaceholder = 'Search…',
  onSearchChange,
  filters = [],
  onReset,
  showReset,
  extra,
}: SearchFilterBarProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <Space wrap size="small" className="flex-1">
        <Input
          allowClear
          prefix={<Search className="h-3.5 w-3.5 text-muted-foreground" />}
          placeholder={searchPlaceholder}
          value={searchValue}
          onChange={(e) => onSearchChange(e.target.value)}
          style={{ width: 240 }}
        />
        {filters.map((f) => (
          <Select
            key={f.key}
            value={f.value}
            options={f.options}
            onChange={(val) => f.onChange(String(val))}
            placeholder={f.placeholder}
            style={{ width: f.width ?? 170 }}
          />
        ))}
        {showReset && onReset && (
          <Button icon={<RotateCcw className="h-3.5 w-3.5" />} onClick={onReset}>
            Reset
          </Button>
        )}
      </Space>
      {extra ? <Space size="small">{extra}</Space> : null}
    </div>
  );
}

export function ConfirmAction({ children, ...props }: PopconfirmProps) {
  return <Popconfirm {...props}>{children}</Popconfirm>;
}

export function SectionTabs(props: TabsProps) {
  return <Tabs size="small" {...props} />;
}

export function TimelineList(props: TimelineProps) {
  return <Timeline {...props} />;
}
