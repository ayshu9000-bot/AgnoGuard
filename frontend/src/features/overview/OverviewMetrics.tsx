import { Col, Row } from 'antd';
import { Bot, Boxes, ClipboardCheck, ShieldAlert } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import { describeError } from '@/api/errors';
import type { Sourced } from '@/api/services';
import { StatCard } from '@/components/antd/medium';
import { STATUS_COLORS } from '@/theme/antdTheme';
import { ACTIVE_RUN_STATUSES, type AgentSummary, type Assessment, type FindingsPage, type Product } from '@/types/domain';
import { pluralize } from '@/lib/utils';

interface OverviewMetricsProps {
  products: UseQueryResult<Sourced<Product[]>, Error>;
  assessments: UseQueryResult<Sourced<Assessment[]>, Error>;
  agents: UseQueryResult<Sourced<AgentSummary[]>, Error>;
  findings: UseQueryResult<Sourced<FindingsPage>, Error>;
  productId: string | null;
}

/** Values are derived strictly from backend responses; unavailable data renders as "—". */
export function OverviewMetrics({ products, assessments, agents, findings, productId }: OverviewMetricsProps) {
  const errorHint = (q: { error: unknown }) => describeError(q.error).title;

  const productCount = products.data ? products.data.data.length : '—';

  const scopedAssessments = assessments.data?.data.filter((a) => !productId || a.productId === productId);
  const activeAssessments = scopedAssessments ? scopedAssessments.filter((a) => ACTIVE_RUN_STATUSES.has(a.status)) : null;
  const awaitingApproval = activeAssessments?.filter((a) => a.status === 'awaiting_approval').length ?? 0;

  const agentList = agents.data?.data;
  const runningAgents = agentList ? agentList.filter((a) => a.state === 'running').length : '—';

  const findingItems = findings.data?.data.items.filter((f) => !productId || f.productId === productId);
  const openFindings = findings.data ? (productId ? (findingItems?.length ?? 0) : findings.data.data.total) : '—';
  const critical = findingItems?.filter((f) => f.severity === 'critical').length ?? 0;

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} sm={12} xl={6}>
        <StatCard
          title="Registered products"
          prefix={<Boxes className="h-4 w-4 text-primary" />}
          value={productCount}
          loading={products.isPending}
          subtitle={products.isError ? errorHint(products) : 'Products under AgnoGuard governance'}
        />
      </Col>
      <Col xs={24} sm={12} xl={6}>
        <StatCard
          title="Active assessments"
          prefix={<ClipboardCheck className="h-4 w-4 text-primary" />}
          value={activeAssessments ? activeAssessments.length : '—'}
          loading={assessments.isPending}
          subtitle={
            assessments.isError
              ? errorHint(assessments)
              : awaitingApproval > 0
                ? `${awaitingApproval} waiting for approval`
                : 'None waiting for approval'
          }
        />
      </Col>
      <Col xs={24} sm={12} xl={6}>
        <StatCard
          title="Active AI agents"
          prefix={<Bot className="h-4 w-4 text-primary" />}
          value={runningAgents}
          loading={agents.isPending}
          subtitle={agents.isError ? errorHint(agents) : agentList ? `of ${pluralize(agentList.length, 'registered agent')}` : ''}
        />
      </Col>
      <Col xs={24} sm={12} xl={6}>
        <StatCard
          title="Open findings"
          prefix={<ShieldAlert className="h-4 w-4" style={critical > 0 ? { color: STATUS_COLORS.error } : undefined} />}
          value={openFindings}
          loading={findings.isPending}
          valueStyle={critical > 0 ? { color: STATUS_COLORS.error } : undefined}
          subtitle={findings.isError ? errorHint(findings) : critical > 0 ? `${critical} critical` : 'No critical findings'}
        />
      </Col>
    </Row>
  );
}
