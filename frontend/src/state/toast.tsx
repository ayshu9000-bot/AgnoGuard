import { createContext, useContext, useMemo, type ReactNode } from 'react';
import { App as AntApp } from 'antd';

interface ToastMessage {
  severity?: 'success' | 'error' | 'info' | 'warn';
  summary: string;
  detail?: string;
  life?: number;
}

interface ToastContextValue {
  show: (msg: ToastMessage) => void;
  success: (summary: string, detail?: string) => void;
  error: (summary: string, detail?: string) => void;
  info: (summary: string, detail?: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function AppToastProvider({ children }: { children: ReactNode }) {
  const { notification } = AntApp.useApp();

  const value = useMemo<ToastContextValue>(
    () => ({
      show: ({ severity = 'info', summary, detail, life }) => {
        const type = severity === 'warn' ? 'warning' : severity;
        notification[type]({
          message: summary,
          description: detail,
          duration: life ? life / 1000 : 4,
          placement: 'topRight',
        });
      },
      success: (summary, detail) =>
        notification.success({ message: summary, description: detail, duration: 4, placement: 'topRight' }),
      error: (summary, detail) =>
        notification.error({ message: summary, description: detail, duration: 5, placement: 'topRight' }),
      info: (summary, detail) =>
        notification.info({ message: summary, description: detail, duration: 4, placement: 'topRight' }),
    }),
    [notification],
  );

  return <ToastContext.Provider value={value}>{children}</ToastContext.Provider>;
}

export function useAppToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useAppToast must be used within AppToastProvider');
  return ctx;
}
