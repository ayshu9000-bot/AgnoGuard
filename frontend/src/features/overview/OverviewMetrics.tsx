import { Bot, Boxes, ClipboardCheck, ShieldAlert } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import { describeError } from '@/api/errors';
import type { Sourced } from '@/api/services';
import { ACTIVE_RUN_STATUSES, type AgentSummary, type Assessment, type FindingsPage, type Product } from '@/types/domain';
import { pluralize } from '@/lib/utils';
import { MetricCard } from './MetricCard';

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

  const productCount = products.data ? products.data.data.length : null;

  const scopedAssessments = assessments.data?.data.filter((a) => !productId || a.productId === productId);
  const activeAssessments = scopedAssessments ? scopedAssessments.filter((a) => ACTIVE_RUN_STATUSES.has(a.status)) : null;
  const awaitingApproval = activeAssessments?.filter((a) => a.status === 'awaiting_approval').length ?? 0;

  const agentList = agents.data?.data;
  const runningAgents = agentList ? agentList.filter((a) => a.state === 'running').length : null;

  const findingItems = findings.data?.data.items.filter((f) => !productId || f.productId === productId);
  const openFindings = findings.data ? (productId ? (findingItems?.length ?? 0) : findings.data.data.total) : null;
  const critical = findingItems?.filter((f) => f.severity === 'critical').length ?? 0;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <MetricCard
        label="Registered products"
        icon={Boxes}
        value={productCount}
        loading={products.isPending}
        hint={products.isError ? errorHint(products) : 'Products under AgnoGuard governance'}
      />
      <MetricCard
        label="Active assessments"
        icon={ClipboardCheck}
        value={activeAssessments ? activeAssessments.length : null}
        loading={assessments.isPending}
        info="Assessments that are pending, planning, waiting for approval or running."
        hint={
          assessments.isError
            ? errorHint(assessments)
            : awaitingApproval > 0
              ? `${awaitingApproval} waiting for approval`
              : 'None waiting for approval'
        }
      />
      <MetricCard
        label="Active AI agents"
        icon={Bot}
        value={runningAgents}
        loading={agents.isPending}
        info="Agents currently executing an objective, as reported by the orchestrator."
        hint={agents.isError ? errorHint(agents) : agentList ? `of ${pluralize(agentList.length, 'registered agent')}` : ''}
      />
      <MetricCard
        label="Open findings"
        icon={ShieldAlert}
        value={openFindings}
        loading={findings.isPending}
        emphasis={critical > 0 ? 'danger' : 'none'}
        info="Unresolved findings produced by testing and security tools."
        hint={findings.isError ? errorHint(findings) : critical > 0 ? `${critical} critical` : 'No critical findings'}
      />
    </div>
  );
}
