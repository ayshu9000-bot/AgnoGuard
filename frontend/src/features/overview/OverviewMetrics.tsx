import { Col, Row } from 'antd';
import { Activity, Boxes, CheckCircle2, ShieldAlert, ShieldCheck, AlertOctagon } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import { describeError } from '@/api/errors';
import type { Sourced } from '@/api/services';
import { StatCard } from '@/components/antd/medium';
import { STATUS_COLORS } from '@/theme/antdTheme';
import { ACTIVE_RUN_STATUSES, type AgentSummary, type Assessment, type FindingsPage, type Product } from '@/types/domain';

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

  const finishedAssessments = scopedAssessments?.filter((a) => !ACTIVE_RUN_STATUSES.has(a.status) && a.verdict) ?? [];
  const passedAssessments = finishedAssessments.filter((a) => a.verdict === 'pass').length;
  const passRate = finishedAssessments.length > 0 ? `${Math.round((passedAssessments / finishedAssessments.length) * 100)}%` : '—';

  const latestAssessment = scopedAssessments?.[0];
  const eligibility = latestAssessment?.verdict
    ? latestAssessment.verdict === 'pass'
      ? 'Eligible'
      : latestAssessment.verdict === 'fail'
        ? 'Blocked'
        : 'Pending'
    : '—';

  const agentList = agents.data?.data;
  const runningAgents = agentList ? agentList.filter((a) => a.state === 'running').length : 0;

  const findingItems = findings.data?.data.items.filter((f) => !productId || f.productId === productId);
  const openFindings = findings.data ? (productId ? (findingItems?.length ?? 0) : findings.data.data.total) : '—';
  const critical = findingItems?.filter((f) => f.severity === 'critical').length ?? 0;

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="Total Projects"
          prefix={<Boxes className="h-4 w-4 text-primary" />}
          value={productCount}
          loading={products.isPending}
          subtitle={products.isError ? errorHint(products) : 'Under assurance'}
        />
      </Col>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="Active Executions"
          prefix={<Activity className="h-4 w-4 text-primary" />}
          value={activeAssessments ? activeAssessments.length : '—'}
          loading={assessments.isPending}
          subtitle={
            assessments.isError
              ? errorHint(assessments)
              : awaitingApproval > 0
                ? `${awaitingApproval} awaiting approval`
                : `${runningAgents} AI agents running`
          }
        />
      </Col>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="QA Pass Rate"
          prefix={<CheckCircle2 className="h-4 w-4 text-primary" />}
          value={passRate}
          loading={assessments.isPending}
          subtitle={finishedAssessments.length > 0 ? `${passedAssessments} of ${finishedAssessments.length} passed` : 'No completed runs'}
        />
      </Col>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="Security Findings"
          prefix={<ShieldAlert className="h-4 w-4 text-primary" />}
          value={openFindings}
          loading={findings.isPending}
          subtitle={findings.isError ? errorHint(findings) : 'Open across scans'}
        />
      </Col>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="Critical Vulnerabilities"
          prefix={<AlertOctagon className="h-4 w-4" style={{ color: critical > 0 ? STATUS_COLORS.error : STATUS_COLORS.success }} />}
          value={findings.data ? critical : '—'}
          loading={findings.isPending}
          valueStyle={critical > 0 ? { color: STATUS_COLORS.error } : undefined}
          subtitle={critical > 0 ? 'Immediate action needed' : 'No critical issues'}
        />
      </Col>
      <Col xs={24} sm={12} lg={8} xl={4}>
        <StatCard
          title="Release Eligibility"
          prefix={
            <ShieldCheck
              className="h-4 w-4"
              style={{ color: eligibility === 'Eligible' ? STATUS_COLORS.success : eligibility === 'Blocked' ? STATUS_COLORS.error : STATUS_COLORS.neutral }}
            />
          }
          value={eligibility}
          loading={assessments.isPending}
          valueStyle={{
            color: eligibility === 'Eligible' ? STATUS_COLORS.success : eligibility === 'Blocked' ? STATUS_COLORS.error : undefined,
          }}
          subtitle={latestAssessment ? `Latest: ${latestAssessment.status.replace('_', ' ')}` : 'No assessments yet'}
        />
      </Col>
    </Row>
  );
}
