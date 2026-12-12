import { theme as antdTheme, type ThemeConfig } from 'antd';
import type { Theme } from '@/state/theme';

export const STATUS_COLORS = {
  success: '#10B981',
  warning: '#F59E0B',
  error: '#F43F5E',
  info: '#38BDF8',
  neutral: '#64748B',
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
      colorPrimary: isDark ? '#818CF8' : '#4F46E5',
      colorPrimaryHover: isDark ? '#A5B4FC' : '#4338CA',
      colorPrimaryActive: isDark ? '#6366F1' : '#3730A3',
      colorSuccess: isDark ? '#34D399' : '#10B981',
      colorWarning: isDark ? '#FBBF24' : '#D97706',
      colorError: isDark ? '#FB7185' : '#E11D48',
      colorInfo: isDark ? '#38BDF8' : '#2563EB',
      fontFamily: "Inter, 'Inter Variable', system-ui, -apple-system, sans-serif",
      fontFamilyCode: "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
      fontSize: 13,
      borderRadius: 10,
      borderRadiusSM: 8,
      borderRadiusLG: 12,
      controlHeight: 34,
      controlHeightSM: 28,
      controlHeightLG: 40,
      colorBgLayout: isDark ? '#090C12' : '#F7F9FC',
      colorBgContainer: isDark ? '#111622' : '#FFFFFF',
      colorBgElevated: isDark ? '#151B2B' : '#FFFFFF',
      colorText: isDark ? '#E8EEF8' : '#131A29',
      colorTextSecondary: isDark ? '#8F9BB3' : '#5B667A',
      // WCAG AA: antd's own placeholder grey is too faint to read.
      colorTextPlaceholder: isDark ? '#8F9BB3' : '#5B667A',
      colorTextDescription: isDark ? '#8F9BB3' : '#5B667A',
      colorBorder: isDark ? '#20293D' : '#E2E8F0',
      colorBorderSecondary: isDark ? '#1A2233' : '#EDF2F7',
      boxShadowSecondary: isDark
        ? '0 16px 36px -10px rgba(0, 0, 0, 0.6)'
        : '0 10px 28px -8px rgba(15, 23, 42, 0.12)',
    },
    components: {
      Layout: {
        headerBg: isDark ? '#0D121C' : '#FFFFFF',
        headerHeight: 56,
        headerPadding: '0 20px',
        siderBg: isDark ? '#0C1018' : '#F1F4F9',
        bodyBg: isDark ? '#090C12' : '#F7F9FC',
      },
      Menu: {
        itemHeight: 36,
        itemBorderRadius: 8,
        itemMarginInline: 10,
        itemSelectedBg: isDark ? 'rgba(129, 140, 248, 0.14)' : '#EEF2FF',
        itemSelectedColor: isDark ? '#C7D2FE' : '#4338CA',
        itemHoverBg: isDark ? 'rgba(255, 255, 255, 0.04)' : 'rgba(15, 23, 42, 0.04)',
        itemColor: isDark ? '#CBD5E1' : '#334155',
        groupTitleColor: isDark ? '#64748B' : '#64748B',
      },
      Card: {
        paddingLG: 18,
        borderRadiusLG: 12,
        headerBg: 'transparent',
      },
      Table: {
        colorTextDisabled: isDark ? '#8F9BB3' : '#5B667A', // the "nothing here" text
        cellPaddingBlock: 11,
        cellPaddingInline: 14,
        headerBg: isDark ? '#151B2A' : '#F8FAFC',
        headerColor: isDark ? '#8F9BB3' : '#647087',
        rowHoverBg: isDark ? 'rgba(129, 140, 248, 0.06)' : '#F8FAFC',
        borderColor: isDark ? '#1C2436' : '#E2E8F0',
      },
      Tabs: {
        itemSelectedColor: isDark ? '#A5B4FC' : '#4F46E5',
        inkBarColor: isDark ? '#818CF8' : '#4F46E5',
        itemHoverColor: isDark ? '#E8EEF8' : '#131A29',
      },
      Button: {
        primaryColor: isDark ? '#0B111E' : '#FFFFFF', // white on the light-indigo dark button fails contrast
        fontWeight: 500,
        primaryShadow: isDark ? '0 0 18px -4px rgba(129, 140, 248, 0.45)' : '0 2px 6px rgba(79, 70, 229, 0.25)',
      },
      // The avatar background borrows the placeholder colour; keep it dark behind white initials.
      Avatar: { colorTextPlaceholder: isDark ? '#475569' : '#64748B' },
      Breadcrumb: { itemColor: isDark ? '#8F9BB3' : '#5B667A', linkColor: isDark ? '#8F9BB3' : '#5B667A' },
      Tag: {
        borderRadiusSM: 9999,
      },
    },
  };
}
