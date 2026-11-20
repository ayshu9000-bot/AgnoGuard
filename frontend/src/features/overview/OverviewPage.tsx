import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Workflow } from 'lucide-react';
import { useAgents, useAssessments, useOpenFindings, usePlatformStatus, useProducts } from '@/api/queries';
import { BackendNotConfiguredError } from '@/api/errors';
import { env } from '@/config/env';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { Button, buttonVariants } from '@/components/ui/button';
import { DataSourceBadge, Notice } from '@/components/ui/feedback';
import { Tooltip } from '@/components/ui/tooltip';
import type { Assessment } from '@/types/domain';
import { useWorkspaceStore } from '@/state/workspace';
import { AgentActivity } from './AgentActivity';
import { CreateAssessmentDialog } from './CreateAssessmentDialog';
import { OverviewMetrics } from './OverviewMetrics';
import { PlatformStatusCard } from './PlatformStatusCard';
import { ProductHealth } from './ProductHealth';
import { RecentAssessments } from './RecentAssessments';
import { RecentFindings } from './RecentFindings';

export function OverviewPage() {
  const products = useProducts();
  const assessments = useAssessments();
  const agents = useAgents();
  const findings = useOpenFindings();
  const platform = usePlatformStatus();
  const productId = useWorkspaceStore((s) => s.selectedProductId);

  const [createOpen, setCreateOpen] = useState(false);
  const [created, setCreated] = useState<Assessment | null>(null);

  const notConfigured = products.error instanceof BackendNotConfiguredError;
  const isSample = products.data?.source === 'sample';
  // Assessments arrive with the Testing module; until then the button stays disabled.
  const ASSESSMENTS_AVAILABLE = false;
  const canCreate = ASSESSMENTS_AVAILABLE && products.data?.source === 'live' && products.data.data.length > 0;
  const createDisabledReason = !env.apiBaseUrl
    ? 'Backend not connected'
    : !ASSESSMENTS_AVAILABLE
      ? 'Coming with Testing'
      : products.data && products.data.data.length === 0
        ? 'Add a product first'
        : 'Loading…';

  const createButton = (
    <EditOnly>
      <Button onClick={() => setCreateOpen(true)} disabled={!canCreate}>
        <Plus />
        New assessment
      </Button>
    </EditOnly>
  );

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <PageHeader
        title="Engineering overview"
        description="Products, assessments, agent activity and findings across your AgnoGuard workspace."
        badge={isSample ? <DataSourceBadge source="sample" /> : undefined}
        actions={
          canCreate ? (
            createButton
          ) : (
            <Tooltip content={createDisabledReason}>
              <span tabIndex={0} className="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {createButton}
              </span>
            </Tooltip>
          )
        }
      />

      {notConfigured && (
        <Notice
          tone="info"
          title="Connect AgnoGuard to see your engineering data"
          action={
            <Link to="/agent-studio" className={buttonVariants({ variant: 'outline', size: 'sm' })}>
              <Workflow /> Open Agent Studio
            </Link>
          }
        >
          No backend is configured, so nothing below is populated. Set <code className="font-mono text-xs">VITE_API_BASE_URL</code>{' '}
          in <code className="font-mono text-xs">frontend/.env</code> and restart the dev server. You can still design workflows in
          Agent Studio.
        </Notice>
      )}

      {isSample && (
        <Notice tone="warning" title="You are viewing development sample data">
          These records are fictional and exist only to develop the interface. They do not describe any real product, run or
          finding.
        </Notice>
      )}

      {created && (
        <Notice
          tone="success"
          title={`Assessment ${created.id} requested`}
          action={
            <Button variant="ghost" size="sm" onClick={() => setCreated(null)}>
              Dismiss
            </Button>
          }
        >
          The Planning Agent will propose a plan. Follow progress in{' '}
          <Link className="font-medium text-primary hover:underline" to={`/agent-studio?mode=live&assessment=${encodeURIComponent(created.id)}`}>
            Live Execution
          </Link>
          .
        </Notice>
      )}

      <OverviewMetrics products={products} assessments={assessments} agents={agents} findings={findings} productId={productId} />

      <div className="grid gap-6 xl:grid-cols-3">
        <RecentAssessments className="xl:col-span-2" query={assessments} productId={productId} />
        <PlatformStatusCard query={platform} />
      </div>

      <ProductHealth products={products} assessments={assessments} findings={findings} productId={productId} />

      <div className="grid gap-6 xl:grid-cols-2">
        <AgentActivity query={agents} />
        <RecentFindings query={findings} productId={productId} />
      </div>

      {canCreate && (
        <CreateAssessmentDialog
          open={createOpen}
          onOpenChange={setCreateOpen}
          products={products.data?.data ?? []}
          defaultProductId={productId}
          onCreated={setCreated}
        />
      )}
    </div>
  );
}
