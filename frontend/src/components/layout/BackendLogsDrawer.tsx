import { useCallback, useEffect, useState } from 'react';
import { Button, Card, Drawer, Empty, Space, Tabs, Typography } from 'antd';
import { RotateCw, Server } from 'lucide-react';
import { apiRequest } from '@/api/client';
import { endpoints } from '@/api/endpoints';
import { useAgentRunList, useAllRuns, useAuditLogs } from '@/api/queries';
import { StatusTag } from '@/components/antd/small';
import { formatRelative } from '@/lib/utils';

interface BackendLogsDrawerProps {
  open: boolean;
  onHide: () => void;
}

export function BackendLogsDrawer({ open, onHide }: BackendLogsDrawerProps) {
  const agentRuns = useAgentRunList({ limit: 30 });
  const testRuns = useAllRuns();
  const auditLogs = useAuditLogs({ limit: 40 });
  const [backendLog, setBackendLog] = useState<string>('');
  const [frontendLog, setFrontendLog] = useState<string>('');

  const loadProcessLogs = useCallback(async () => {
    try {
      const [be, fe] = await Promise.all([
        apiRequest<{ content: string }>(endpoints.systemProcessLogs('backend')),
        apiRequest<{ content: string }>(endpoints.systemProcessLogs('frontend')),
      ]);
      setBackendLog(be.content || '');
      setFrontendLog(fe.content || '');
    } catch {
      // Ignore transient fetch errors
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void loadProcessLogs();
    const t = window.setInterval(() => void loadProcessLogs(), 5000);
    return () => window.clearInterval(t);
  }, [open, loadProcessLogs]);

  const refreshAll = () => {
    void agentRuns.refetch();
    void testRuns.refetch();
    void auditLogs.refetch();
    void loadProcessLogs();
  };

  const runs = agentRuns.data?.items ?? [];
  const checks = testRuns.data ?? [];
  const audits = auditLogs.data ?? [];

  return (
    <Drawer
      open={open}
      onClose={onHide}
      size={440}
      mask={false}
      title={
        <Space size="small">
          <Server className="h-4 w-4 text-primary" />
          <span>Live System Logs</span>
        </Space>
      }
      extra={
        <Button type="text" size="small" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={refreshAll} title="Refresh logs" />
      }
    >
      <Tabs
        size="small"
        items={[
          {
            key: 'checks',
            label: `Test & Build (${checks.length})`,
            children: (
              <div className="space-y-2">
                {checks.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No test or build runs recorded." />
                ) : (
                  checks.map((r) => (
                    <Card key={r.id} size="small">
                      <div className="flex items-center justify-between gap-2">
                        <Typography.Text strong ellipsis>
                          {r.productName || r.capability}
                        </Typography.Text>
                        <StatusTag status={r.status} />
                      </div>
                      <div className="mt-1 flex items-center justify-between text-xs text-muted-foreground">
                        <span>
                          {r.capability} · {r.tool || 'runner'}
                        </span>
                        <span>{formatRelative(r.createdAt)}</span>
                      </div>
                      {r.statusDetail && (
                        <div className="mt-1.5 font-mono text-xs text-foreground/80 break-words">{r.statusDetail}</div>
                      )}
                    </Card>
                  ))
                )}
              </div>
            ),
          },
          {
            key: 'agent-runs',
            label: `Agent Runs (${runs.length})`,
            children: (
              <div className="space-y-2">
                {runs.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No agent runs recorded." />
                ) : (
                  runs.map((r) => (
                    <Card key={r.id} size="small">
                      <div className="flex items-center justify-between gap-2">
                        <Typography.Text strong ellipsis>
                          {r.agentName}
                        </Typography.Text>
                        <StatusTag status={r.status} />
                      </div>
                      <div className="mt-1 flex items-center justify-between text-xs text-muted-foreground">
                        <span>{r.productName ?? 'Global'}</span>
                        <span>{formatRelative(r.createdAt)}</span>
                      </div>
                      {(r.error || r.summary || r.statusDetail) && (
                        <div className="mt-1.5 font-mono text-xs text-foreground/80 break-words">
                          {r.error ?? r.summary ?? r.statusDetail}
                        </div>
                      )}
                    </Card>
                  ))
                )}
              </div>
            ),
          },
          {
            key: 'audit',
            label: `Audit (${audits.length})`,
            children: (
              <div className="space-y-2">
                {audits.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No audit events recorded." />
                ) : (
                  audits.map((a) => (
                    <Card key={a.id} size="small">
                      <div className="flex items-center justify-between gap-2">
                        <StatusTag
                          status={a.action.includes('blocked') || a.action.includes('failed') ? 'error' : 'default'}
                          label={a.action}
                        />
                        <span className="text-xs text-muted-foreground">{a.ts ? formatRelative(a.ts) : '—'}</span>
                      </div>
                      <div className="mt-1 font-mono text-xs text-muted-foreground">
                        {a.actor} {a.target_id ? `→ ${a.target_id}` : ''}
                      </div>
                      {a.detail && (
                        <div className="mt-1 font-mono text-[11px] text-foreground/80 break-all">
                          {JSON.stringify(a.detail)}
                        </div>
                      )}
                    </Card>
                  ))
                )}
              </div>
            ),
          },
          {
            key: 'backend-console',
            label: 'Backend Log',
            children: (
              <pre className="max-h-[65vh] overflow-auto rounded-lg border bg-muted/30 p-3 font-mono text-[11px] leading-relaxed text-foreground whitespace-pre-wrap break-words">
                {backendLog || 'No backend.log output yet.'}
              </pre>
            ),
          },
          {
            key: 'frontend-console',
            label: 'Frontend Log',
            children: (
              <pre className="max-h-[65vh] overflow-auto rounded-lg border bg-muted/30 p-3 font-mono text-[11px] leading-relaxed text-foreground whitespace-pre-wrap break-words">
                {frontendLog || 'No frontend.log output yet.'}
              </pre>
            ),
          },
        ]}
      />
    </Drawer>
  );
}
