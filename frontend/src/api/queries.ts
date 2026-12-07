import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { DeploymentApproval, DeploymentPlan } from '@/types/deployments';
import type {
  AgentChatTurn,
  AgentSummary,
  AssessmentInput,
  AuditQuery,
  RunInputRequest,
  Product,
  ProductSettings,
  RegisterGithubRequest,
  Role,
  SetTargetRequest,
  StartRunRequest,
  TestPlan,
  TestRun,
  WorkflowStepInput,
} from '@/types/domain';
import {
  testRunService,
  planService,
  authService,
  auditService,
  usersService,
  agentService,
  agentManagementService,
  agentConfigService,
  agentRunService,
  aiSettingsService,
  configService,
  deploymentService,
  assessmentService,
  findingService,
  platformService,
  productService,
  userService,
  commandCenterService,
  type AgentCatalog,
  type AgentConfigInput,
  type RunFilters,
  type RegisterZipInput,
  runtimeService,
  type Sourced,
} from './services';

export const queryKeys = {
  currentUser: ['current-user'] as const,
  authStatus: ['auth-status'] as const,
  users: ['users'] as const,
  platformStatus: ['platform-status'] as const,
  products: ['products'] as const,
  product: (id: string) => ['products', id] as const,
  assessments: ['assessments'] as const,
  agents: ['agents'] as const,
  openFindings: ['findings', 'open'] as const,
  aiSettings: ['settings', 'ai'] as const,
  productRuns: (id: string) => ['products', id, 'runs'] as const,
  testRun: (id: string) => ['test-runs', id] as const,
  productPlans: (id: string) => ['products', id, 'plans'] as const,
  commandCenterOverview: ['command-center', 'overview'] as const,
};

const isPending = (p: Product) => p.status === 'queued' || p.status === 'processing';
/** A product page refreshes while its source is prepared or one of its checks is running. */
const isBusy = (p: Product) =>
  isPending(p) ||
  p.assessment?.status === 'running' ||
  p.sandbox.status === 'building' ||
  p.sandbox.status === 'starting' ||
  p.sandbox.explanation?.status === 'pending' ||
  // A report still being built: keep checking, or "Building Report…" stays on screen after it is done.
  ['waiting', 'queued', 'building'].includes(p.assessment?.report?.status ?? '');

export const useCurrentUser = () =>
  useQuery({ queryKey: queryKeys.currentUser, queryFn: ({ signal }) => userService.current(signal), staleTime: 5 * 60_000 });

// ── Sign-in and users ────────────────────────────────────────────────────────
export const useAuthStatus = () =>
  useQuery({ queryKey: queryKeys.authStatus, queryFn: ({ signal }) => authService.status(signal), staleTime: 60_000, retry: false });

/** After signing in or out, every cached answer belongs to someone else: start fresh. */
function useAuthMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== queryKeys.authStatus[0] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.authStatus });
    },
  });
}

export const useLogin = () => useAuthMutation((input: { email: string; password: string }) => authService.login(input));
export const useSetup = () =>
  useAuthMutation((input: { name: string; email: string; password: string }) => authService.setup(input));
export const useLogout = () => useAuthMutation(() => authService.logout());
export const useChangePassword = () =>
  useMutation({ mutationFn: (input: { currentPassword: string; newPassword: string }) => authService.changePassword(input) });

/** The signed-in user's role (sample mode: viewer). Only hides buttons; the backend enforces it. */
export function useRole(): Role | null {
  const user = useCurrentUser().data?.data;
  const role = user?.roles[0];
  return role === 'admin' || role === 'tester' || role === 'viewer' ? role : null;
}

/** Testers and admins can change things; viewers only read. */
export const useCanEdit = () => {
  const role = useRole();
  return role === 'admin' || role === 'tester';
};

export const useUsers = () => useQuery({ queryKey: queryKeys.users, queryFn: ({ signal }) => usersService.list(signal) });

function useUsersMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void queryClient.invalidateQueries({ queryKey: queryKeys.users }) });
}

export const useCreateUser = () =>
  useUsersMutation((input: { name: string; email: string; role: Role; password: string }) => usersService.create(input));
export const useUpdateUser = () =>
  useUsersMutation((input: { id: string; name?: string; role?: Role; active?: boolean; password?: string }) => {
    const { id, ...rest } = input;
    return usersService.update(id, rest);
  });
export const useDeleteUser = () => useUsersMutation((id: string) => usersService.remove(id));

export const usePlatformStatus = () =>
  useQuery({ queryKey: queryKeys.platformStatus, queryFn: ({ signal }) => platformService.status(signal), refetchInterval: 60_000 });

export const useProducts = () =>
  useQuery({
    queryKey: queryKeys.products,
    queryFn: ({ signal }) => productService.list(signal),
    // Poll only while a product is being prepared — real backend status, no simulated progress.
    refetchInterval: (q) => ((q.state.data as Sourced<Product[]> | undefined)?.data.some(isPending) ? 1500 : false),
  });

export const useProduct = (id: string) =>
  useQuery({
    queryKey: queryKeys.product(id),
    queryFn: ({ signal }) => productService.get(id, signal),
    refetchInterval: (q) => (q.state.data && isBusy(q.state.data) ? 1500 : false),
  });

export const useAssessments = () =>
  useQuery({ queryKey: queryKeys.assessments, queryFn: ({ signal }) => assessmentService.list(signal), refetchInterval: 30_000 });

const agentCatalogQuery = {
  queryKey: queryKeys.agents,
  queryFn: ({ signal }: { signal: AbortSignal }) => agentService.catalog(signal),
  refetchInterval: 30_000,
};

export const useAgents = () => useQuery({ ...agentCatalogQuery, select: (c: Sourced<AgentCatalog>): Sourced<AgentSummary[]> => ({ ...c, data: c.data.items }) });

/** The platforms agents are grouped by (web, mobile…), from the same cached request as useAgents. */
export const useAgentPlatforms = () => useQuery({ ...agentCatalogQuery, select: (c: Sourced<AgentCatalog>) => c.data.platforms });

/**
 * Whether the agent's model answers: one short real call, remembered for 5 minutes.
 * Refreshed whenever the agents are (e.g. after a configuration is saved).
 */
export const useAgentConnection = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: ['agents', id, 'connection'] as const,
    queryFn: () => agentService.chat(id, { message: 'Reply with the single word: OK', history: [] }),
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  });

/** Send one chat message to an agent's model. */
export const useAgentChat = (id: string) =>
  useMutation({ mutationFn: (input: { message: string; history: AgentChatTurn[]; productId?: string | null }) => agentService.chat(id, input) });

/** Configuration and prompt versions of one agent (built-in or custom), newest first. */
export const useAgentVersions = (id: string | null) =>
  useQuery({ queryKey: ['agents', id, 'versions'] as const, queryFn: ({ signal }) => agentService.versions(id!, signal), enabled: Boolean(id) });

/** One exact version, e.g. the one an assessment was planned with. Never changes once written. */
export const useAgentVersion = (id: string | null, version: number | null | undefined) =>
  useQuery({
    queryKey: ['agents', id, 'versions', version ?? 0] as const,
    queryFn: ({ signal }) => agentService.version(id!, version!, signal),
    enabled: Boolean(id) && version != null,
    staleTime: Infinity,
  });

/** Every registered agent and what it did in one assessment. Refreshed by the live event stream. */
export const useAssessmentAgents = (assessmentId: string) =>
  useQuery({ queryKey: ['assessments', assessmentId, 'agents'] as const, queryFn: ({ signal }) => agentService.forAssessment(assessmentId, signal) });

export const useCommandCenterOverview = (refetchInterval = 15_000) =>
  useQuery({
    queryKey: queryKeys.commandCenterOverview,
    queryFn: ({ signal }) => commandCenterService.getOverview(signal),
    staleTime: 10_000,
    refetchInterval,
  });

/** One agent's saved configuration, for all products or one. Admin only: other roles get a 403. */
export const useAgentConfig = (id: string, productId: string | null, enabled = true) =>
  useQuery({
    queryKey: ['agents', id, 'config', productId ?? 'all'] as const,
    queryFn: ({ signal }) => agentConfigService.get(id, productId, signal),
    enabled,
    staleTime: 0,
    retry: false,
  });

export function useSaveAgentConfig(id: string, productId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: AgentConfigInput) => agentConfigService.save(id, productId, input),
    onSuccess: (saved) => {
      queryClient.setQueryData(['agents', id, 'config', productId ?? 'all'], saved);
      void queryClient.invalidateQueries({ queryKey: queryKeys.agents }); // includes ['agents', id, 'versions']
      void queryClient.invalidateQueries({ queryKey: queryKeys.commandCenterOverview });
    },
  });
}

// ── Agent runs ──
const agentRunActive = (s: string) => s === 'queued' || s === 'running';

export const useAgentInfo = (id: string | null) =>
  useQuery({ queryKey: ['agents', id, 'info'] as const, queryFn: ({ signal }) => agentRunService.agent(id!, signal), enabled: Boolean(id), staleTime: 60_000 });

/** Run history, newest first. Refreshes every 2 s while any listed run is waiting or running. */
export const useAgentRunList = (filters: RunFilters) =>
  useQuery({
    queryKey: ['agent-runs', 'list', filters] as const,
    queryFn: ({ signal }) => agentRunService.list(filters, signal),
    refetchInterval: (q) => (q.state.data?.items.some((r) => agentRunActive(r.status)) ? 2000 : 15_000),
  });

export const useAgentRun = (id: string | null) =>
  useQuery({
    queryKey: ['agent-runs', id] as const,
    queryFn: ({ signal }) => agentRunService.get(id!, signal),
    enabled: Boolean(id),
    refetchInterval: (q) => (q.state.data && agentRunActive(q.state.data.status) ? 1500 : false),
  });

export const useAgentRunTools = (id: string | null, active: boolean) =>
  useQuery({
    queryKey: ['agent-runs', id, 'tools'] as const,
    queryFn: ({ signal }) => agentRunService.tools(id!, signal),
    enabled: Boolean(id),
    refetchInterval: active ? 1500 : false,
  });

export function useStartAgentRun(agentId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (v: { productId: string | null; params: Record<string, unknown>; key: string }) => agentRunService.start(agentId, { productId: v.productId, params: v.params }, v.key),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['agent-runs'] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.agents });
    },
  });
}

export function useCancelAgentRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => agentRunService.cancel(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['agent-runs'] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.agents });
    },
  });
}

export const useOpenFindings = () =>
  useQuery({ queryKey: queryKeys.openFindings, queryFn: ({ signal }) => findingService.listOpen(signal) });

/** Open findings of one product, with their proof. Refreshes while the scan is running. */
export const useProductFindings = (productId: string, active: boolean) =>
  useQuery({
    queryKey: ['findings', 'product', productId] as const,
    queryFn: ({ signal }) => findingService.forProduct(productId, signal),
    refetchInterval: active ? 4000 : false,
  });

const runActive = (r: TestRun) => r.status === 'queued' || r.status === 'running';

export const useProductRuns = (productId: string) =>
  useQuery({
    queryKey: queryKeys.productRuns(productId),
    queryFn: ({ signal }) => testRunService.list(productId, signal),
    refetchInterval: (q) => (q.state.data?.some(runActive) ? 2000 : false),
  });

/** Latest runs across products; one check, or all. */
export const useAllRuns = (capability?: string) =>
  useQuery({
    queryKey: ['test-runs', 'all', capability ?? 'all'] as const,
    queryFn: ({ signal }) => testRunService.listAll(capability, signal),
    refetchInterval: (q) => (q.state.data?.some(runActive) ? 3000 : 30_000),
  });

export const useTestRun = (runId: string) =>
  useQuery({
    queryKey: queryKeys.testRun(runId),
    queryFn: ({ signal }) => testRunService.get(runId, signal),
    refetchInterval: (q) => (q.state.data && runActive(q.state.data) ? 2000 : false),
  });

export function useStartRun(productId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: StartRunRequest) => testRunService.start(productId, input),
    // Invalidating the product also refreshes its runs (shared key prefix) and check states.
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: queryKeys.product(productId) }),
  });
}

export function useCancelRun(run: TestRun) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => testRunService.cancel(run.id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.testRun(run.id) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.product(run.productId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.productRuns(run.productId) });
    },
  });
}

/** Answer a waiting check; it goes back on the queue and continues where it stopped. */
export function useProvideRunInput(run: TestRun) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: RunInputRequest) => testRunService.provideInput(run.id, input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.testRun(run.id) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.product(run.productId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.productRuns(run.productId) });
    },
  });
}

/** Whether AgnoGuard must be restarted to use the latest fixes (checked every 20 seconds). */
export const useRuntime = () =>
  useQuery({ queryKey: ['runtime'] as const, queryFn: ({ signal }) => runtimeService.status(signal), refetchInterval: 20_000, retry: false });

export const useAiSettings = () =>
  useQuery({ queryKey: queryKeys.aiSettings, queryFn: ({ signal }) => aiSettingsService.get(signal) });

/** Product mutations: every success refreshes the product list and the product itself. */
function useProductMutation<TArgs>(fn: (args: TArgs) => Promise<Product | void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (product) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.products });
      if (product) queryClient.setQueryData(queryKeys.product(product.id), product);
    },
  });
}

export const useRegisterZip = () => useProductMutation((input: RegisterZipInput) => productService.registerZip(input));
export const useNewAssessment = (id: string) =>
  useProductMutation((input: AssessmentInput) => productService.newAssessment(id, input));
export const useSaveWorkflow = () =>
  useProductMutation((input: { assessmentId: string; steps: WorkflowStepInput[] }) => productService.saveWorkflow(input.assessmentId, input.steps));
export const useResetWorkflow = () => useProductMutation((assessmentId: string) => productService.resetWorkflow(assessmentId));
export const useFinishAssessment = () => useProductMutation((assessmentId: string) => productService.finishAssessment(assessmentId));
export const useRebuildReport = () => useProductMutation((assessmentId: string) => productService.rebuildReport(assessmentId));
/** The report of one assessment (not only the product's newest); refreshes while it is being built. */
export const useAssessmentReport = (assessmentId: string) =>
  useQuery({
    queryKey: ['assessments', assessmentId, 'report'] as const,
    queryFn: ({ signal }) => productService.assessmentReport(assessmentId, signal),
    refetchInterval: (q) => (q.state.data && ['waiting', 'queued', 'building'].includes(q.state.data.status) ? 1500 : false),
    staleTime: 0,
  });
export const useRegisterGithub = () => useProductMutation((input: RegisterGithubRequest) => productService.registerGithub(input));
export const useStartSandbox = (id: string) => useProductMutation(() => productService.startSandbox(id));
export const useRunCheck = (id: string) =>
  useQuery({ queryKey: ['products', id, 'run-check'] as const, queryFn: ({ signal }) => productService.runCheck(id, signal), refetchInterval: 60_000 });

export const useProductSettings = (id: string) =>
  useQuery({ queryKey: ['products', id, 'settings'] as const, queryFn: ({ signal }) => productService.settings(id, signal) });

function useSettingsMutation<TArgs>(id: string, fn: (args: TArgs) => Promise<ProductSettings>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (data) => queryClient.setQueryData(['products', id, 'settings'], data),
  });
}

export const usePutSetting = (id: string) =>
  useSettingsMutation(id, (input: { scope: 'app' | 'test' | 'login'; name: string; value: string; secret: boolean }) => productService.putSetting(id, input));
export const useDeleteSetting = (id: string) =>
  useSettingsMutation(id, (input: { scope: string; name: string }) => productService.deleteSetting(id, input.scope, input.name));

export const useExplainSandbox = (id: string) => useProductMutation(() => productService.explainSandbox(id));
export const useExplainSource = (id: string) => useProductMutation(() => productService.explainSource(id));
export const useStopSandbox = (id: string) => useProductMutation(() => productService.stopSandbox(id));
export const useSandboxLogs = (id: string, enabled: boolean, stream: 'all' | 'frontend' | 'backend' = 'all') =>
  useQuery({
    queryKey: ['products', id, 'sandbox-logs', stream] as const,
    queryFn: ({ signal }) => productService.sandboxLogs(id, signal, stream),
    enabled,
    staleTime: 0,
  });
/** Follows a build: refreshes every 1.5 s while it is building or starting. */
export const useSandboxActivity = (id: string, active: boolean, full = false) =>
  useQuery({
    queryKey: ['products', id, 'sandbox-activity', full] as const,
    queryFn: ({ signal }) => productService.sandboxActivity(id, full, signal),
    refetchInterval: active ? 1500 : false,
    staleTime: 0,
  });
export const useSetTarget = (id: string) => useProductMutation((input: SetTargetRequest) => productService.setTarget(id, input));
export const useClearTarget = (id: string) => useProductMutation(() => productService.clearTarget(id));
export const useRediscover = (id: string) => useProductMutation(() => productService.rediscover(id));
export const useConfirmPreflight = (id: string) => useProductMutation(() => productService.confirm(id));
export const useDeleteProduct = (id: string) => useProductMutation(() => productService.remove(id));

function useAiMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.aiSettings });
      void queryClient.invalidateQueries({ queryKey: queryKeys.platformStatus });
    },
  });
}

export const useTestAiKey = () => useAiMutation(() => aiSettingsService.test());

export const useAppConfig = () =>
  useQuery({ queryKey: ['settings', 'config'] as const, queryFn: ({ signal }) => configService.get(signal), staleTime: 5 * 60_000 });

const planActive = (p: TestPlan) => p.status === 'drafting' || p.status === 'running';

export const useProductPlans = (productId: string) =>
  useQuery({
    queryKey: queryKeys.productPlans(productId),
    queryFn: ({ signal }) => planService.list(productId, signal),
    refetchInterval: (q) => (q.state.data?.some(planActive) ? 1500 : false),
  });

/** Make, run or stop a plan. Runs started by a plan show up in the product's runs and checks. */
export function usePlanActions(productId: string) {
  const queryClient = useQueryClient();
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.productPlans(productId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.product(productId) });
  };
  return {
    create: useMutation({ mutationFn: (request: string) => planService.create(productId, request), onSuccess: refresh }),
    run: useMutation({ mutationFn: (v: { id: string; approved: boolean }) => planService.run(v.id, v.approved), onSuccess: refresh }),
    cancel: useMutation({ mutationFn: (id: string) => planService.cancel(id), onSuccess: refresh }),
  };
}

// ── Custom Agent Management, Templates, Versions, Playground & Audit Logs ──

export const useAgentTemplates = () =>
  useQuery({ queryKey: ['agent-templates'] as const, queryFn: ({ signal }) => agentManagementService.templates(signal), staleTime: 5 * 60_000 });

export const useCredentialRefs = (enabled = true) =>
  useQuery({ queryKey: ['credential-refs'] as const, queryFn: ({ signal }) => agentManagementService.credentialRefs(signal), enabled, retry: false });

export const useCustomAgents = () =>
  useQuery({ queryKey: ['custom-agents'] as const, queryFn: ({ signal }) => agentManagementService.listCustom(signal) });

export const useCustomAgentVersions = (agentId: string | null) =>
  useQuery({
    queryKey: ['custom-agents', agentId, 'versions'] as const,
    queryFn: ({ signal }) => agentManagementService.versions(agentId!, signal),
    enabled: Boolean(agentId),
  });

/** One page of the audit log. The previous page stays on screen while the next one loads. */
export const useAuditPage = (params: AuditQuery) =>
  useQuery({
    queryKey: ['audit', params] as const,
    queryFn: ({ signal }) => auditService.page(params, signal),
    placeholderData: keepPreviousData,
  });

/** Downloads the audit log (with the current filters) as a CSV file. */
export const useAuditExport = () =>
  useMutation({
    mutationFn: async (params: AuditQuery) => {
      const csv = await auditService.csv(params);
      const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'agnoguard-audit-log.csv';
      link.click();
      URL.revokeObjectURL(url);
    },
  });

export const useAuditLogs = (params?: { action?: string; targetId?: string; limit?: number }) =>
  useQuery({
    queryKey: ['audit-logs', params ?? {}] as const,
    queryFn: ({ signal }) => agentManagementService.auditLogs(params, signal),
  });

export function useCustomAgentMutations() {
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['custom-agents'] });
    void qc.invalidateQueries({ queryKey: queryKeys.agents });
    void qc.invalidateQueries({ queryKey: queryKeys.commandCenterOverview });
    void qc.invalidateQueries({ queryKey: ['audit-logs'] });
  };
  return {
    create: useMutation({ mutationFn: agentManagementService.createCustom, onSuccess: refresh }),
    update: useMutation({
      mutationFn: ({ id, input }: { id: string; input: import('@/types/agent-management').CustomAgentInput }) =>
        agentManagementService.updateCustom(id, input),
      onSuccess: (_, v) => {
        refresh();
        void qc.invalidateQueries({ queryKey: ['custom-agents', v.id, 'versions'] });
      },
    }),
    publish: useMutation({ mutationFn: (id: string) => agentManagementService.publishCustom(id), onSuccess: refresh }),
    rollback: useMutation({
      mutationFn: ({ id, version }: { id: string; version: number }) => agentManagementService.rollbackCustom(id, version),
      onSuccess: (_, v) => {
        refresh();
        void qc.invalidateQueries({ queryKey: ['custom-agents', v.id, 'versions'] });
      },
    }),
    playground: useMutation({
      mutationFn: ({ id, prompt, product_id }: { id: string; prompt: string; product_id?: string | null }) =>
        agentManagementService.playground(id, { prompt, product_id }),
      onSuccess: () => {
        void qc.invalidateQueries({ queryKey: ['agent-runs'] });
        void qc.invalidateQueries({ queryKey: ['audit-logs'] });
      },
    }),
  };
}
// ── Deployments ──
export const useDeploymentOptions = () =>
  useQuery({ queryKey: ['deployments', 'options'] as const, queryFn: ({ signal }) => deploymentService.options(signal), staleTime: Infinity });

export const useDeployments = (productId: string | null) =>
  useQuery({
    queryKey: ['deployments', 'product', productId] as const,
    queryFn: ({ signal }) => deploymentService.list(productId!, signal),
    enabled: Boolean(productId),
  });

function useDeploymentMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['deployments', 'product'] }) });
}

export const usePlanDeployment = () =>
  useMutation({ mutationFn: (input: { assessment_id: string; target_environment: string; strategy_override: string | null }) => deploymentService.plan(input) });
export const useApproveDeployment = () =>
  useMutation({ mutationFn: (a: { plan: DeploymentPlan; decision: 'approved' | 'rejected'; comment: string }) => deploymentService.approve(a.plan, a.decision, a.comment) });
export const useExecuteDeployment = () =>
  useDeploymentMutation((a: { plan: DeploymentPlan; approval: DeploymentApproval }) => deploymentService.execute(a.plan, a.approval));
export const useRollbackDeployment = () => useDeploymentMutation((a: { id: string; reason: string }) => deploymentService.rollback(a.id, a.reason));
export const useDeploymentHealth = () => useMutation({ mutationFn: (id: string) => deploymentService.health(id) });
