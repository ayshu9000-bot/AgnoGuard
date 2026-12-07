import { useState } from 'react';
import { Alert, Button, Space, Spin } from 'antd';
import { Link } from 'react-router-dom';
import { Building2, Clock, Plus, RotateCw, Settings } from 'lucide-react';
import { useCommandCenterOverview } from '@/api/queries';
import { PageHeader } from '@/components/layout/PageHeader';
import { SummaryCards } from './components/SummaryCards';
import { OrganizationsSection } from './components/OrganizationsSection';
import { RecentActivitySection } from './components/RecentActivitySection';
import { AgentHealthSection } from './components/AgentHealthSection';
import { ModelProvidersSection } from './components/ModelProvidersSection';
import { ConnectedToolsSection } from './components/ConnectedToolsSection';
import { AddAgentModal } from './components/AddAgentModal';
import { ManageOrganizationsModal } from './components/ManageOrganizationsModal';

export function AgentCommandCenterPage() {
  const { data: response, isLoading, isError, error, refetch, isFetching } = useCommandCenterOverview();

  const [addAgentOpen, setAddAgentOpen] = useState(false);
  const [manageOrgsOpen, setManageOrgsOpen] = useState(false);
  const [selectedOrgFilter, setSelectedOrgFilter] = useState<string | null>(null);

  const formatRefreshedAt = (iso?: string) => {
    if (!iso) return 'Just now';
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    } catch {
      return iso;
    }
  };

  if (isLoading) {
    return (
      <div className="flex h-full min-h-[400px] items-center justify-center">
        <Spin tip="Loading Agent Command Center..." />
      </div>
    );
  }

  if (isError || !response) {
    return (
      <div className="mx-auto max-w-2xl p-6">
        <Alert
          type="error"
          showIcon
          message="Failed to load Agent Command Center"
          description={error instanceof Error ? error.message : 'An error occurred while fetching agent workforce telemetry.'}
          action={
            <Button size="small" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={() => refetch()}>
              Retry Connection
            </Button>
          }
        />
      </div>
    );
  }

  const overview = response;

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <PageHeader
        title="Agent Command Center"
        description="Unified telemetry across AI organizations, agent health, model providers, and connected tools."
        actions={
          <Space wrap size="small">
            <span className="mr-1 inline-flex items-center gap-1 text-xs text-muted-foreground">
              <Clock className="h-3.5 w-3.5" />
              Updated: {formatRefreshedAt(overview.refreshed_at)}
            </span>
            <Button
              icon={<RotateCw className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />}
              onClick={() => refetch()}
              disabled={isFetching}
            >
              Refresh
            </Button>
            <Button icon={<Building2 className="h-3.5 w-3.5" />} onClick={() => setManageOrgsOpen(true)}>
              Organizations
            </Button>
            <Button type="primary" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setAddAgentOpen(true)}>
              Add Agent
            </Button>
            <Link to="/settings">
              <Button icon={<Settings className="h-3.5 w-3.5" />}>Settings</Button>
            </Link>
          </Space>
        }
      />

      <SummaryCards summary={overview.summary} />

      <OrganizationsSection organizations={overview.organizations} onSelectOrg={(orgId) => setSelectedOrgFilter(orgId)} />

      <RecentActivitySection activity={overview.recent_activity} />

      <AgentHealthSection
        agents={overview.agent_health}
        selectedOrgFilter={selectedOrgFilter}
        onClearOrgFilter={() => setSelectedOrgFilter(null)}
      />

      <ModelProvidersSection providers={overview.model_providers} />

      <ConnectedToolsSection tools={overview.tools} />

      <AddAgentModal open={addAgentOpen} onClose={() => setAddAgentOpen(false)} />

      <ManageOrganizationsModal
        open={manageOrgsOpen}
        onClose={() => setManageOrgsOpen(false)}
        organizations={overview.organizations}
      />
    </div>
  );
}
