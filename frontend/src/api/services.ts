import { env } from '@/config/env';
import {
  SAMPLE_AGENTS,
  SAMPLE_ASSESSMENTS,
  SAMPLE_FINDINGS,
  SAMPLE_PLATFORM_STATUS,
  SAMPLE_PRODUCTS,
  SAMPLE_USER,
} from '@/data/sample';
import type {
  AgentChatReply,
  AgentChatTurn,
  AgentPlatform,
  AiSettings,
  AppConfig,
  AppUser,
  AuthStatus,
  Role,
  AssessmentInput,
  StartRunRequest,
  AgentConfig,
  AgentInfo,
  AgentRunDetail,
  AgentRunRow,
  AgentToolCall,
  SandboxActivity,
  TestRun,
  TestRunRow,
  TestRunDetail,
  TestPlan,
  RegisterGithubRequest,
  RiskTier,
  SetTargetRequest,
  TargetEnvironment,
  AgentSummary,
  Assessment,
  AssessmentReport,
  CurrentUser,
  FindingsPage,
  Finding,
  ListResponse,
  PlatformComponentStatus,
  Product,
  ProductSettings, RunCheck,
  WorkflowStepInput,
} from '@/types/domain';
import type { CommandCenterOverviewResponse } from '@/types/command-center';
import type { AuditPage, AuditQuery, RunInputRequest } from '@/types/domain';
import type { DeploymentApproval, DeploymentHealthCheck, DeploymentOptions, DeploymentPlan, DeploymentRecord } from '@/types/deployments';
import type { AgentConfigVersion, AssessmentAgents } from '@/types/autonomous';
import type {
  AgentTemplate,
  AgentVersionItem,
  AuditLogItem,
  CredentialRef,
  CustomAgent,
  CustomAgentInput,
  PlaygroundRunResult,
} from '@/types/agent-management';
import { apiRequest, apiUrl } from './client';
import { endpoints } from './endpoints';
import { BackendNotConfiguredError } from './errors';

export type DataSource = 'live' | 'sample';

/** Every read is tagged with its origin so the UI can label sample data explicitly. */
export interface Sourced<T> {
  data: T;
  source: DataSource;
}

/**
 * Live API when configured. Sample data only in development, only when explicitly
 * enabled, and only when no backend is configured. A failing live API is reported
 * as an error — it is never masked with sample data.
 */
async function resolve<T>(live: () => Promise<T>, sample: () => T): Promise<Sourced<T>> {
  if (env.apiBaseUrl) return { data: await live(), source: 'live' };
  if (env.sampleDataEnabled) return { data: sample(), source: 'sample' };
  throw new BackendNotConfiguredError();
}

/** Write operations always need a real backend. */
async function live<T>(fn: () => Promise<T>): Promise<T> {
  if (!env.apiBaseUrl) throw new BackendNotConfiguredError();
  return fn();
}

export interface RegisterZipInput extends AssessmentInput {
  file: File;
  name: string;
  environment: TargetEnvironment;
  riskTier: RiskTier;
}

export const productService = {
  list: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<ListResponse<Product>>(endpoints.products, { signal }).then((r) => r.items),
      () => SAMPLE_PRODUCTS,
    ),
  get: (id: string, signal?: AbortSignal) => live(() => apiRequest<Product>(endpoints.product(id), { signal })),
  registerZip: (input: RegisterZipInput) =>
    live(() => {
      const form = new FormData();
      form.append('file', input.file);
      form.append('name', input.name);
      form.append('environment', input.environment);
      form.append('riskTier', input.riskTier);
      form.append('checks', input.checks.join(','));
      form.append('ownerEmail', input.ownerEmail);
      return apiRequest<Product>(endpoints.productZip, { method: 'POST', body: form });
    }),
  newAssessment: (id: string, input: AssessmentInput) =>
    live(() => apiRequest<Product>(endpoints.productAssessments(id), { method: 'POST', body: input })),
  saveWorkflow: (assessmentId: string, steps: WorkflowStepInput[]) =>
    live(() => apiRequest<Product>(endpoints.assessmentWorkflow(assessmentId), { method: 'PUT', body: { steps } })),
  resetWorkflow: (assessmentId: string) => live(() => apiRequest<Product>(endpoints.assessmentWorkflow(assessmentId), { method: 'DELETE' })),
  /** Stop running checks, start nothing more, build the report now. */
  finishAssessment: (assessmentId: string) => live(() => apiRequest<Product>(endpoints.assessmentFinish(assessmentId), { method: 'POST' })),
  assessmentReport: (assessmentId: string, signal?: AbortSignal) =>
    live(() => apiRequest<AssessmentReport | null>(endpoints.assessmentReport(assessmentId), { signal })),
  rebuildReport: (assessmentId: string) => live(() => apiRequest<Product>(endpoints.assessmentReport(assessmentId), { method: 'POST' })),
  reportUrl: (reportId: string, kind: 'html' | 'pdf' | 'csv', download = false) =>
    apiUrl(endpoints.reportFile(reportId, kind)) + (download ? '?download=true' : ''),
  startSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandbox(id), { method: 'POST' })),
  runCheck: (id: string, signal?: AbortSignal) =>
    live(() => apiRequest<RunCheck>(endpoints.productRunCheck(id), { signal })),
  settings: (id: string, signal?: AbortSignal) => live(() => apiRequest<ProductSettings>(endpoints.productSettings(id), { signal })),
  putSetting: (id: string, input: { scope: 'app' | 'test' | 'login'; name: string; value: string; secret: boolean }) =>
    live(() => apiRequest<ProductSettings>(endpoints.productSettings(id), { method: 'PUT', body: input })),
  deleteSetting: (id: string, scope: string, name: string) =>
    live(() => apiRequest<ProductSettings>(endpoints.productSetting(id, scope, name), { method: 'DELETE' })),
  explainSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandboxExplain(id), { method: 'POST' })),
  explainSource: (id: string) => live(() => apiRequest<Product>(endpoints.productSourceExplain(id), { method: 'POST' })),
  stopSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandbox(id), { method: 'DELETE' })),
  sandboxLogs: (id: string, signal?: AbortSignal, stream: 'all' | 'frontend' | 'backend' = 'all') =>
    live(() => apiRequest<string>(endpoints.productSandboxLogs(id, stream), { signal, responseType: 'text' })),
  sandboxActivity: (id: string, full: boolean, signal?: AbortSignal) => live(() => apiRequest<SandboxActivity>(endpoints.productSandboxActivity(id, full), { signal })),
  registerGithub: (input: RegisterGithubRequest) =>
    live(() => apiRequest<Product>(endpoints.productGithub, { method: 'POST', body: input })),
  setTarget: (id: string, input: SetTargetRequest) =>
    live(() => apiRequest<Product>(endpoints.productTarget(id), { method: 'PUT', body: input })),
  clearTarget: (id: string) => live(() => apiRequest<Product>(endpoints.productTarget(id), { method: 'DELETE' })),
  rediscover: (id: string) => live(() => apiRequest<Product>(endpoints.productRediscover(id), { method: 'POST' })),
  confirm: (id: string) => live(() => apiRequest<Product>(endpoints.productConfirm(id), { method: 'POST' })),
  remove: (id: string) => live(() => apiRequest<void>(endpoints.product(id), { method: 'DELETE' })),
};

export const testRunService = {
  list: (productId: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<TestRun>>(endpoints.productRuns(productId), { signal }).then((r) => r.items)),
  listAll: (capability: string | undefined, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<TestRunRow>>(endpoints.testRuns(capability), { signal }).then((r) => r.items)),
  start: (productId: string, input: StartRunRequest) =>
    live(() => apiRequest<TestRun>(endpoints.productRuns(productId), { method: 'POST', body: input })),
  get: (runId: string, signal?: AbortSignal) => live(() => apiRequest<TestRunDetail>(endpoints.testRun(runId), { signal })),
  cancel: (runId: string) => live(() => apiRequest<TestRun>(endpoints.testRunCancel(runId), { method: 'POST' })),
  /** Answer a check that stopped because the app asked for a sign-in or code. */
  provideInput: (runId: string, input: RunInputRequest) =>
    live(() => apiRequest<TestRun>(endpoints.testRunInput(runId), { method: 'POST', body: input })),
  artifactUrl: (runId: string, name: string) => apiUrl(endpoints.testRunArtifact(runId, name)),
};

export const planService = {
  list: (productId: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<TestPlan>>(endpoints.productPlans(productId), { signal }).then((r) => r.items)),
  create: (productId: string, request: string) =>
    live(() => apiRequest<TestPlan>(endpoints.productPlans(productId), { method: 'POST', body: { request } })),
  run: (planId: string, approved: boolean) => live(() => apiRequest<TestPlan>(endpoints.planRun(planId), { method: 'POST', body: { approved } })),
  cancel: (planId: string) => live(() => apiRequest<TestPlan>(endpoints.planCancel(planId), { method: 'POST' })),
};

export const aiSettingsService = {
  get: (signal?: AbortSignal) => live(() => apiRequest<AiSettings>(endpoints.aiSettings, { signal })),
  test: () => live(() => apiRequest<{ ok: boolean; message: string }>(endpoints.aiSettingsTest, { method: 'POST' })),
};

/** Settings from backend/.env (read-only in the UI). */
export const configService = {
  get: (signal?: AbortSignal) => live(() => apiRequest<AppConfig>(endpoints.config, { signal })),
};

export const deploymentService = {
  options: (signal?: AbortSignal) => live(() => apiRequest<DeploymentOptions>(endpoints.deploymentOptions, { signal })),
  list: (productId: string, signal?: AbortSignal) => live(() => apiRequest<DeploymentRecord[]>(endpoints.productDeployments(productId), { signal })),
  plan: (input: { assessment_id: string; target_environment: string; strategy_override: string | null }) =>
    live(() => apiRequest<DeploymentPlan>(endpoints.deploymentPlan, { method: 'POST', body: input })),
  approve: (plan: DeploymentPlan, decision: 'approved' | 'rejected', comment: string) =>
    live(() =>
      apiRequest<DeploymentApproval>(endpoints.deploymentApprove, {
        method: 'POST',
        body: {
          plan,
          req: { plan_id: plan.plan_id, passport_id: plan.passport_id, target_environment: plan.target_environment, decision, comment },
        },
      }),
    ),
  /** The passport is taken from the assessment by the backend. */
  execute: (plan: DeploymentPlan, approval: DeploymentApproval) =>
    live(() => apiRequest<DeploymentRecord>(endpoints.deploymentExecute, { method: 'POST', body: { plan, approval } })),
  health: (id: string) => live(() => apiRequest<DeploymentHealthCheck[]>(endpoints.deploymentHealth(id))),
  rollback: (id: string, reason: string) =>
    live(() => apiRequest<DeploymentRecord>(endpoints.deploymentRollback(id), { method: 'POST', body: { reason, authorized: true } })),
};

export const assessmentService = {
  list: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<ListResponse<Assessment>>(endpoints.assessments, { signal }).then((r) => r.items),
      () => SAMPLE_ASSESSMENTS,
    ),
};

export interface AgentCatalog {
  items: AgentSummary[];
  platforms: AgentPlatform[];
}

interface AgentChatWire {
  ok: boolean; reply: string | null; error: string | null; provider: string; model: string;
  latency_ms: number; prompt_tokens?: number; completion_tokens?: number;
}

export const agentService = {
  /** Every agent plus the platforms they are grouped by. */
  catalog: (signal?: AbortSignal) =>
    resolve<AgentCatalog>(
      () =>
        apiRequest<ListResponse<AgentSummary> & { platforms?: AgentPlatform[] }>(`${endpoints.agents}?scope=all`, { signal }).then((r) => ({
          items: r.items,
          platforms: r.platforms ?? [],
        })),
      () => ({ items: SAMPLE_AGENTS, platforms: [] }),
    ),
  /** One message to the agent's own model: proves it is connected. Nothing is saved. */
  chat: (id: string, input: { message: string; history: AgentChatTurn[]; productId?: string | null }) =>
    live(() =>
      apiRequest<AgentChatWire>(endpoints.agentChat(id), {
        method: 'POST',
        body: { message: input.message, history: input.history, product_id: input.productId ?? null },
      }).then(
        (w): AgentChatReply => ({
          ok: w.ok,
          reply: w.reply,
          error: w.error,
          provider: w.provider,
          model: w.model,
          latencyMs: w.latency_ms,
          promptTokens: w.prompt_tokens,
          completionTokens: w.completion_tokens,
        }),
      ),
    ),
  versions: (id: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<AgentConfigVersion>>(endpoints.agentVersions(id), { signal }).then((r) => r.items)),
  version: (id: string, version: number, signal?: AbortSignal) =>
    live(() => apiRequest<AgentConfigVersion>(endpoints.agentVersion(id, version), { signal })),
  forAssessment: (assessmentId: string, signal?: AbortSignal) =>
    live(() => apiRequest<AssessmentAgents>(endpoints.assessmentAgents(assessmentId), { signal })),
};

/** The backend sends snake_case here; the rest of the app uses camelCase. */
interface AgentConfigWire {
  agent_id: string;
  product_id: string | null;
  saved: boolean;
  enabled: boolean;
  provider_override: AgentConfig['providerOverride'];
  model_override: string | null;
  temperature: number | null;
  max_tokens: number;
  timeout_s: number;
  parameters: Record<string, unknown>;
  updated_at: string | null;
}

export const fromWire = (w: AgentConfigWire): AgentConfig => ({
  agentId: w.agent_id,
  productId: w.product_id,
  saved: w.saved,
  enabled: w.enabled,
  providerOverride: w.provider_override,
  modelOverride: w.model_override,
  temperature: w.temperature,
  maxTokens: w.max_tokens,
  timeoutS: w.timeout_s,
  parameters: w.parameters ?? {},
  updatedAt: w.updated_at,
});

export type AgentConfigInput = Pick<AgentConfig, 'enabled' | 'providerOverride' | 'modelOverride' | 'temperature' | 'maxTokens' | 'timeoutS' | 'parameters'>;

export const toWire = (c: AgentConfigInput) => ({
  enabled: c.enabled,
  provider_override: c.providerOverride,
  model_override: c.modelOverride,
  temperature: c.temperature,
  max_tokens: c.maxTokens,
  timeout_s: c.timeoutS,
  parameters: c.parameters,
});

export const agentConfigService = {
  get: (id: string, productId: string | null, signal?: AbortSignal) =>
    live(() => apiRequest<AgentConfigWire>(endpoints.agentConfig(id, productId), { signal }).then(fromWire)),
  save: (id: string, productId: string | null, input: AgentConfigInput) =>
    live(() => apiRequest<AgentConfigWire>(endpoints.agentConfig(id, productId), { method: 'PUT', body: toWire(input) }).then(fromWire)),
};

// ── Agent runs: the backend sends snake_case here ──
interface RunRowWire {
  id: string; agent_id: string; agent_name: string; product_id: string | null; product_name: string | null; status: AgentRunRow['status'];
  status_detail: string | null; summary: string | null; error_code: string | null; error: string | null;
  created_at: string; started_at: string | null; finished_at: string | null; duration_ms: number | null;
}
interface RunDetailWire extends RunRowWire {
  can_cancel: boolean; assessment_id: string | null; input: Record<string, unknown>; output: Record<string, unknown> | null;
  provider: string | null; model: string | null; prompt_tokens: number; completion_tokens: number; total_cost_usd: number;
}
interface ToolCallWire {
  id: string; tool_name: string; arguments: Record<string, unknown>; output: Record<string, unknown> | null;
  status: string; error: string | null; duration_ms: number; executed_at: string;
}
interface AgentInfoWire { id: string; name: string; runnable: boolean; uses_ai: boolean; input_schema: Record<string, unknown> | null }

export const runRow = (w: RunRowWire): AgentRunRow => ({
  id: w.id, agentId: w.agent_id, agentName: w.agent_name, productId: w.product_id, productName: w.product_name, status: w.status,
  statusDetail: w.status_detail, summary: w.summary, errorCode: w.error_code, error: w.error,
  createdAt: w.created_at, startedAt: w.started_at, finishedAt: w.finished_at, durationMs: w.duration_ms,
});
export const runDetail = (w: RunDetailWire): AgentRunDetail => ({
  ...runRow(w), canCancel: w.can_cancel, assessmentId: w.assessment_id, input: w.input ?? {}, output: w.output, provider: w.provider, model: w.model,
  promptTokens: w.prompt_tokens, completionTokens: w.completion_tokens, totalCostUsd: w.total_cost_usd,
});
export const toolCall = (w: ToolCallWire): AgentToolCall => ({
  id: w.id, toolName: w.tool_name, arguments: w.arguments ?? {}, output: w.output, status: w.status, error: w.error, durationMs: w.duration_ms, executedAt: w.executed_at,
});

export interface RunFilters { agentId?: string; productId?: string; status?: string; limit?: number }

export const agentRunService = {
  agent: (id: string, signal?: AbortSignal) =>
    live(() =>
      apiRequest<AgentInfoWire>(endpoints.agent(id), { signal }).then((w): AgentInfo => ({ id: w.id, name: w.name, runnable: w.runnable, usesAi: w.uses_ai, inputSchema: w.input_schema })),
    ),
  /** The Idempotency-Key makes a repeated send the same run, never a second one. */
  start: (agentId: string, input: { productId: string | null; params: Record<string, unknown> }, key: string) =>
    live(() =>
      apiRequest<{ run_id: string; status: AgentRunRow['status']; idempotent?: boolean }>(endpoints.agentRuns(agentId), {
        method: 'POST',
        body: { product_id: input.productId, params: input.params },
        headers: { 'Idempotency-Key': key },
      }).then((w) => ({ runId: w.run_id, status: w.status, idempotent: Boolean(w.idempotent) })),
    ),
  list: (filters: RunFilters, signal?: AbortSignal) =>
    live(() => apiRequest<{ items: RunRowWire[]; total: number }>(endpoints.agentRunList(filters), { signal }).then((r) => ({ items: r.items.map(runRow), total: r.total }))),
  get: (id: string, signal?: AbortSignal) => live(() => apiRequest<RunDetailWire>(endpoints.agentRun(id), { signal }).then(runDetail)),
  tools: (id: string, signal?: AbortSignal) => live(() => apiRequest<{ items: ToolCallWire[] }>(endpoints.agentRunTools(id), { signal }).then((r) => r.items.map(toolCall))),
  cancel: (id: string) => live(() => apiRequest<{ status: string; message?: string }>(endpoints.agentRunCancel(id), { method: 'POST' })),
};

export const findingService = {
  listOpen: (signal?: AbortSignal) =>
    resolve<FindingsPage>(
      () =>
        apiRequest<ListResponse<Finding>>(endpoints.findings({ status: 'open', limit: 50 }), { signal }).then((r) => ({
          items: r.items,
          total: r.total ?? r.items.length,
        })),
      () => ({ items: SAMPLE_FINDINGS, total: SAMPLE_FINDINGS.length }),
    ),
  forProduct: (productId: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<Finding>>(endpoints.findings({ productId }), { signal }).then((r) => r.items)),
};

export const runtimeService = {
  /** Is the code on disk newer than the code the backend is running? */
  status: (signal?: AbortSignal) => live(() => apiRequest<{ startedAt: number; restartNeeded: boolean }>(endpoints.runtime, { signal })),
};

export const platformService = {
  status: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<ListResponse<PlatformComponentStatus>>(endpoints.platformStatus, { signal }).then((r) => r.items),
      () => SAMPLE_PLATFORM_STATUS,
    ),
};

export const userService = {
  current: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<CurrentUser>(endpoints.currentUser, { signal }),
      () => SAMPLE_USER,
    ),
};

/** Sign-in uses an HttpOnly session cookie set by the backend; the frontend never sees the token. */
export const auditService = {
  page: (params: AuditQuery, signal?: AbortSignal) => live(() => apiRequest<AuditPage>(endpoints.audit(params), { signal })),
  csv: (params: AuditQuery) => live(() => apiRequest<string>(endpoints.auditExport(params), { responseType: 'text' })),
};

export const authService = {
  status: (signal?: AbortSignal) => live(() => apiRequest<AuthStatus>(endpoints.authStatus, { signal })),
  setup: (input: { name: string; email: string; password: string }) =>
    live(() => apiRequest<CurrentUser>(endpoints.authSetup, { method: 'POST', body: input })),
  login: (input: { email: string; password: string }) =>
    live(() => apiRequest<CurrentUser>(endpoints.authLogin, { method: 'POST', body: input })),
  logout: () => live(() => apiRequest<void>(endpoints.authLogout, { method: 'POST' })),
  changePassword: (input: { currentPassword: string; newPassword: string }) =>
    live(() => apiRequest<void>(endpoints.authPassword, { method: 'PUT', body: input })),
};

export const usersService = {
  list: (signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<AppUser>>(endpoints.users, { signal }).then((r) => r.items)),
  create: (input: { name: string; email: string; role: Role; password: string }) =>
    live(() => apiRequest<AppUser>(endpoints.users, { method: 'POST', body: input })),
  update: (id: string, input: { name?: string; role?: Role; active?: boolean; password?: string }) =>
    live(() => apiRequest<AppUser>(endpoints.user(id), { method: 'PUT', body: input })),
  remove: (id: string) => live(() => apiRequest<void>(endpoints.user(id), { method: 'DELETE' })),
};

export const commandCenterService = {
  getOverview: (signal?: AbortSignal) =>
    live(() => apiRequest<CommandCenterOverviewResponse>(endpoints.agentCommandCenterOverview, { signal })),
};

export const agentManagementService = {
  templates: (signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<AgentTemplate>>(endpoints.agentTemplates, { signal }).then((r) => r.items)),
  credentialRefs: (signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<CredentialRef>>(endpoints.credentialRefs, { signal }).then((r) => r.items)),
  listCustom: (signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<CustomAgent>>(endpoints.customAgents, { signal }).then((r) => r.items)),
  createCustom: (input: CustomAgentInput) =>
    live(() => apiRequest<CustomAgent>(endpoints.customAgents, { method: 'POST', body: input })),
  updateCustom: (id: string, input: CustomAgentInput) =>
    live(() => apiRequest<CustomAgent>(endpoints.customAgent(id), { method: 'PUT', body: input })),
  publishCustom: (id: string) =>
    live(() => apiRequest<CustomAgent>(endpoints.customAgentPublish(id), { method: 'POST' })),
  versions: (id: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<AgentVersionItem>>(endpoints.customAgentVersions(id), { signal }).then((r) => r.items)),
  rollbackCustom: (id: string, version: number) =>
    live(() => apiRequest<CustomAgent>(endpoints.customAgentRollback(id, version), { method: 'POST' })),
  playground: (id: string, input: { prompt: string; product_id?: string | null; context?: Record<string, unknown> }) =>
    live(() => apiRequest<PlaygroundRunResult>(endpoints.customAgentPlayground(id), { method: 'POST', body: input })),
  auditLogs: (params?: { action?: string; targetId?: string; limit?: number }, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<AuditLogItem>>(endpoints.auditLogs(params), { signal }).then((r) => r.items)),
};
