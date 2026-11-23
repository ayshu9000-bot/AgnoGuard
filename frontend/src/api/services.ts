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
  AiSettings,
  AppConfig,
  AppUser,
  AuthStatus,
  Role,
  AssessmentInput,
  StartRunRequest,
  TestRun,
  TestRunDetail,
  TestPlan,
  RegisterGithubRequest,
  RiskTier,
  SetTargetRequest,
  TargetEnvironment,
  AgentSummary,
  Assessment,
  CreateAssessmentRequest,
  CurrentUser,
  FindingsPage,
  Finding,
  ListResponse,
  PlatformComponentStatus,
  Product,
  ProductSettings,
  WorkflowStepInput,
} from '@/types/domain';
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
  rebuildReport: (assessmentId: string) => live(() => apiRequest<Product>(endpoints.assessmentReport(assessmentId), { method: 'POST' })),
  reportUrl: (reportId: string, kind: 'html' | 'pdf') => apiUrl(endpoints.reportFile(reportId, kind)),
  startSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandbox(id), { method: 'POST' })),
  settings: (id: string, signal?: AbortSignal) => live(() => apiRequest<ProductSettings>(endpoints.productSettings(id), { signal })),
  putSetting: (id: string, input: { scope: 'app' | 'test'; name: string; value: string; secret: boolean }) =>
    live(() => apiRequest<ProductSettings>(endpoints.productSettings(id), { method: 'PUT', body: input })),
  deleteSetting: (id: string, scope: string, name: string) =>
    live(() => apiRequest<ProductSettings>(endpoints.productSetting(id, scope, name), { method: 'DELETE' })),
  explainSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandboxExplain(id), { method: 'POST' })),
  stopSandbox: (id: string) => live(() => apiRequest<Product>(endpoints.productSandbox(id), { method: 'DELETE' })),
  sandboxLogs: (id: string, signal?: AbortSignal) =>
    live(() => apiRequest<string>(endpoints.productSandboxLogs(id), { signal, responseType: 'text' })),
  registerGithub: (input: RegisterGithubRequest) =>
    live(() => apiRequest<Product>(endpoints.productGithub, { method: 'POST', body: input })),
  setTarget: (id: string, input: SetTargetRequest) =>
    live(() => apiRequest<Product>(endpoints.productTarget(id), { method: 'PUT', body: input })),
  clearTarget: (id: string) => live(() => apiRequest<Product>(endpoints.productTarget(id), { method: 'DELETE' })),
  rediscover: (id: string) => live(() => apiRequest<Product>(endpoints.productRediscover(id), { method: 'POST' })),
  remove: (id: string) => live(() => apiRequest<void>(endpoints.product(id), { method: 'DELETE' })),
};

export const testRunService = {
  list: (productId: string, signal?: AbortSignal) =>
    live(() => apiRequest<ListResponse<TestRun>>(endpoints.productRuns(productId), { signal }).then((r) => r.items)),
  start: (productId: string, input: StartRunRequest) =>
    live(() => apiRequest<TestRun>(endpoints.productRuns(productId), { method: 'POST', body: input })),
  get: (runId: string, signal?: AbortSignal) => live(() => apiRequest<TestRunDetail>(endpoints.testRun(runId), { signal })),
  cancel: (runId: string) => live(() => apiRequest<TestRun>(endpoints.testRunCancel(runId), { method: 'POST' })),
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

export const assessmentService = {
  list: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<ListResponse<Assessment>>(endpoints.assessments, { signal }).then((r) => r.items),
      () => SAMPLE_ASSESSMENTS,
    ),
  /** Creation always goes to the backend, which plans, approves and orchestrates the run. */
  create: async (request: CreateAssessmentRequest) => {
    if (!env.apiBaseUrl) throw new BackendNotConfiguredError();
    return apiRequest<Assessment>(endpoints.assessments, { method: 'POST', body: request });
  },
};

export const agentService = {
  list: (signal?: AbortSignal) =>
    resolve(
      () => apiRequest<ListResponse<AgentSummary>>(endpoints.agents, { signal }).then((r) => r.items),
      () => SAMPLE_AGENTS,
    ),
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
