export interface ExecutionEventItem {
  id: string;
  seq: number;
  assessmentId: string;
  workflowRunId: string | null;
  taskId: string | null;
  agentId: string | null;
  organization: string | null;
  eventType: string;
  status: string;
  severity: 'info' | 'success' | 'warning' | 'error';
  durationMs: number | null;
  correlationId: string | null;
  evidenceRef: string | null;
  details: Record<string, unknown>;
  timestamp: string;
}

export interface PlannedAgentItem {
  agentId: string;
  name: string;
  organization: string;
  role?: string;
  /** The agent's configuration version this plan uses (immutable). */
  configVersion?: number | null;
  promptVersion?: string | null;
  category?: string;
  provider?: string | null;
  model?: string | null;
  temperature?: number | null;
  maxTokens?: number | null;
  timeoutS?: number | null;
  tools: string[];
}

export interface PlannedTaskItem {
  taskId: string;
  title: string;
  domain: string;
  organization: string;
  agentId: string;
  agentName: string;
  tools: string[];
  dependsOn: string[];
  parallelGroup: number;
  requiresApproval: boolean;
  status: string;
  eligible: boolean;
}

export interface AutonomousPlan {
  taskPrompt: string;
  domains: string[];
  needsApproval: boolean;
  applicationProfile: Record<string, unknown>;
  selectedAgents: PlannedAgentItem[];
  tasks: PlannedTaskItem[];
  missingPrerequisites: string[];
}

export type AssessmentAgentStatus =
  | 'selected'
  | 'waiting'
  | 'running'
  | 'completed'
  /** Finished, but none of its AI model calls got a real reply: its tools ran without AI. */
  | 'completed_no_ai'
  | 'failed'
  | 'not_run'
  | 'not_selected'
  | 'disabled';

export interface AssessmentAgentItem {
  id: string;
  name: string;
  organization: string | null;
  role: string;
  category: string | null;
  custom: boolean;
  developmentStatus: string | null;
  enabled: boolean;
  selected: boolean;
  executed: boolean;
  status: AssessmentAgentStatus;
  tasks: string[];
  provider: string | null;
  model: string | null;
  tools: string[];
  configVersion: number | null;
  promptVersion: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  modelCalls: number;
  /** Model calls that got a real (not simulated) reply. */
  modelOk?: number;
  /** null: made no model call. */
  aiConnected?: boolean | null;
  /** The last model error, when a call failed. */
  aiError?: string | null;
  /** False: fixed rules, never an AI model. */
  usesAi?: boolean;
  /** The agent's own checks in this run. */
  checks?: { passed: number; failed: number; blocked: number };
  toolCalls: number;
  lastEvent: string | null;
  lastEventAt: string | null;
}

export interface AssessmentAgents {
  assessmentId: string;
  runStatus: string;
  counts: { registered: number; enabled: number; selected: number; executed: number };
  items: AssessmentAgentItem[];
}

export interface AgentConfigSnapshot {
  id?: string;
  name?: string;
  organization?: string;
  category?: string;
  role?: string;
  enabled?: boolean;
  provider?: string | null;
  model?: string | null;
  temperature?: number | null;
  max_tokens?: number;
  timeout_s?: number;
  system_prompt?: string;
  purpose?: string;
  assigned_tools?: string[];
  execution_scope?: string;
  read_access?: boolean;
  write_access?: boolean;
  requires_approval?: boolean;
  restrictions?: string[];
  max_retries?: number;
  token_budget?: number;
  max_concurrent_runs?: number;
}

export interface AgentConfigVersion {
  id: string;
  agentId: string;
  version: number;
  changeNote: string;
  promptVersion: string;
  snapshot: AgentConfigSnapshot;
  createdBy: string;
  createdAt: string | null;
}

export interface AgentActivityItem {
  agentId: string;
  organization: string;
  currentTask: string;
  status: string;
  startedAt: string;
  endedAt?: string;
  lastActivity: string;
  error?: string | null;
}

export interface PendingApprovalItem {
  approvalId: string;
  graphApprovalId?: string;
  action: string;
  subject: Record<string, unknown>;
  expiresAt?: string | null;
}

export interface AutonomousSnapshot {
  assessmentId: string;
  productId: string;
  productName: string;
  workflowRunId: string | null;
  status: string;
  phase: string;
  currentStage: string;
  progress: number;
  startedAt: string;
  finishedAt: string | null;
  verdict: string | null;
  plan: AutonomousPlan;
  agentActivity: AgentActivityItem[];
  pendingApprovals: PendingApprovalItem[];
  results: {
    verdict?: string;
    reasons?: string[];
    findings?: Array<Record<string, unknown>>;
    auditReport?: Record<string, unknown>;
    riskScore?: Record<string, unknown>;
    releasePassport?: Record<string, unknown>;
  };
  error?: string | null;
  events: ExecutionEventItem[];
}
