import { Button, Col, Row } from 'antd';
import { Link } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { useAgents, useAssessments, useOpenFindings, usePlatformStatus, useProducts } from '@/api/queries';
import { PageHeader } from '@/components/layout/PageHeader';
import { EditOnly } from '@/components/shared/EditOnly';
import { useWorkspaceStore } from '@/state/workspace';
import { AgentActivity } from './AgentActivity';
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

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-6">
      <PageHeader
        title="Overview"
        description="Real-time engineering assurance, security posture, and autonomous agent telemetry."
        actions={
          <EditOnly>
            <Link to="/products?add=1">
              <Button type="primary" icon={<Plus className="h-4 w-4" />}>
                Add product
              </Button>
            </Link>
          </EditOnly>
        }
      />

      <OverviewMetrics products={products} assessments={assessments} agents={agents} findings={findings} productId={productId} />

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={16}>
          <RecentAssessments query={assessments} productId={productId} />
        </Col>
        <Col xs={24} xl={8}>
          <PlatformStatusCard query={platform} />
        </Col>
      </Row>

      <ProductHealth products={products} assessments={assessments} findings={findings} productId={productId} />

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={12}>
          <AgentActivity query={agents} />
        </Col>
        <Col xs={24} xl={12}>
          <RecentFindings query={findings} productId={productId} />
        </Col>
      </Row>
    </div>
  );
}
