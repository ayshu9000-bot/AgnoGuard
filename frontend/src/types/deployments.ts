/** Controlled deployments (backend/app/deployments/schemas.py). The backend sends snake_case here. */

export interface DeploymentOptions {
  environments: string[];
  strategies: string[];
}

export interface DeploymentStep {
  step_id: string;
  order: number;
  name: string;
  action: string;
  target: string;
  timeout_seconds: number;
  rollback_action: string;
  required: boolean;
}

export interface DeploymentRisk {
  risk_id: string;
  severity: 'low' | 'medium' | 'high' | 'critical';
  category: string;
  description: string;
  mitigation: string;
}

export interface DeploymentPlan {
  plan_id: string;
  assessment_id: string;
  product_id: string;
  product_name: string;
  target_environment: string;
  recommended_strategy: string;
  strategy_rationale: string;
  required_infrastructure: string[];
  configuration_variables: Record<string, string>;
  risks: DeploymentRisk[];
  steps: DeploymentStep[];
  rollback_plan: string[];
  requires_human_approval: boolean;
  passport_id: string;
  passport_signature: string;
  created_at: string;
}

export interface DeploymentApproval {
  approval_id: string;
  plan_id: string;
  passport_id: string;
  target_environment: string;
  status: 'approved' | 'rejected';
  decided_by: string;
  decided_at: string;
  expires_at: string;
  comment: string;
  token: string;
}

export interface DeploymentHealthCheck {
  check_id: string;
  check_type: string;
  target: string;
  status: string;
  latency_ms: number;
  detail: string;
  timestamp: string;
}

export interface DeploymentRollback {
  rollback_id: string;
  trigger_reason: string;
  previous_version: string;
  approved_by: string;
  approved_at: string;
  status: string;
  detail: string;
}

export interface DeploymentRecord {
  deployment_id: string;
  plan_id: string;
  product_id: string;
  product_name: string;
  assessment_id: string;
  environment: string;
  strategy: string;
  status: string;
  version: string;
  previous_version: string | null;
  container_id: string | null;
  port: number | null;
  started_at: string;
  completed_at: string | null;
  approval: DeploymentApproval | null;
  health_checks: DeploymentHealthCheck[];
  rollback: DeploymentRollback | null;
  logs: string[];
  status_detail: string;
}
