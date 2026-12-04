import { theme as antdTheme, type ThemeConfig } from 'antd';
import type { Theme } from '@/state/theme';

export const STATUS_COLORS = {
  success: '#16a34a',
  warning: '#d97706',
  error: '#dc2626',
  info: '#2563eb',
  neutral: '#64748b',
} as const;

export function statusTagColor(status?: string | null): string {
  const s = (status ?? '').trim().toLowerCase();
  if (
    s === 'passed' ||
    s === 'completed' ||
    s === 'done' ||
    s === 'ready' ||
    s === 'healthy' ||
    s === 'enabled' ||
    s === 'idle' ||
    s === 'verified' ||
    s === 'live'
  ) {
    return 'success';
  }
  if (s === 'running' || s === 'queued' || s === 'building' || s === 'in_development' || s === 'implemented' || s === 'info') {
    return 'processing';
  }
  if (s === 'failed' || s === 'error' || s === 'timed_out' || s === 'critical' || s === 'high' || s === 'danger') {
    return 'error';
  }
  if (s === 'warning' || s === 'disabled' || s === 'degraded' || s === 'testing' || s === 'blocked' || s === 'cancelled' || s === 'needs-input' || s === 'medium') {
    return 'warning';
  }
  return 'default';
}

export function getAntdTheme(mode: Theme): ThemeConfig {
  const isDark = mode === 'dark';

  return {
    algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: {
      colorPrimary: '#2563eb',
      colorSuccess: STATUS_COLORS.success,
      colorWarning: STATUS_COLORS.warning,
      colorError: STATUS_COLORS.error,
      colorInfo: STATUS_COLORS.info,
      fontFamily: "'Inter Variable', Inter, system-ui, -apple-system, sans-serif",
      fontSize: 13,
      borderRadius: 8,
      borderRadiusSM: 6,
      borderRadiusLG: 10,
      controlHeight: 34,
      controlHeightSM: 28,
      controlHeightLG: 40,
      colorBgLayout: isDark ? '#0b1120' : '#f8fafc',
      colorBgContainer: isDark ? '#111827' : '#ffffff',
      colorBorderSecondary: isDark ? '#1f2937' : '#e2e8f0',
    },
    components: {
      Layout: {
        headerBg: isDark ? '#111827' : '#ffffff',
        headerHeight: 56,
        headerPadding: '0 16px',
        siderBg: isDark ? '#0f172a' : '#ffffff',
        bodyBg: isDark ? '#0b1120' : '#f8fafc',
      },
      Menu: {
        itemHeight: 36,
        itemBorderRadius: 6,
        itemMarginInline: 8,
      },
      Card: {
        paddingLG: 16,
        borderRadiusLG: 10,
      },
      Table: {
        cellPaddingBlock: 10,
        cellPaddingInline: 12,
        headerBg: isDark ? '#1e293b' : '#f8fafc',
      },
      Button: {
        fontWeight: 500,
      },
    },
  };
}
