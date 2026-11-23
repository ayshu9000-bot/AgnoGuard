import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  AssessmentInput,
  CreateAssessmentRequest,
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
  usersService,
  agentService,
  aiSettingsService,
  configService,
  assessmentService,
  findingService,
  platformService,
  productService,
  userService,
  type RegisterZipInput,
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
};

const isPending = (p: Product) => p.status === 'queued' || p.status === 'processing';
/** A product page refreshes while its source is prepared or one of its checks is running. */
const isBusy = (p: Product) =>
  isPending(p) ||
  p.assessment?.status === 'running' ||
  p.sandbox.status === 'building' ||
  p.sandbox.status === 'starting' ||
  p.sandbox.explanation?.status === 'pending';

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

export const useAgents = () =>
  useQuery({ queryKey: queryKeys.agents, queryFn: ({ signal }) => agentService.list(signal), refetchInterval: 30_000 });

export const useOpenFindings = () =>
  useQuery({ queryKey: queryKeys.openFindings, queryFn: ({ signal }) => findingService.listOpen(signal) });

const runActive = (r: TestRun) => r.status === 'queued' || r.status === 'running';

export const useProductRuns = (productId: string) =>
  useQuery({
    queryKey: queryKeys.productRuns(productId),
    queryFn: ({ signal }) => testRunService.list(productId, signal),
    refetchInterval: (q) => (q.state.data?.some(runActive) ? 2000 : false),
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
    },
  });
}

export const useAiSettings = () =>
  useQuery({ queryKey: queryKeys.aiSettings, queryFn: ({ signal }) => aiSettingsService.get(signal) });

export function useCreateAssessment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: CreateAssessmentRequest) => assessmentService.create(request),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.assessments });
      void queryClient.invalidateQueries({ queryKey: queryKeys.agents });
    },
  });
}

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
export const useRegisterGithub = () => useProductMutation((input: RegisterGithubRequest) => productService.registerGithub(input));
export const useStartSandbox = (id: string) => useProductMutation(() => productService.startSandbox(id));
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
  useSettingsMutation(id, (input: { scope: 'app' | 'test'; name: string; value: string; secret: boolean }) => productService.putSetting(id, input));
export const useDeleteSetting = (id: string) =>
  useSettingsMutation(id, (input: { scope: string; name: string }) => productService.deleteSetting(id, input.scope, input.name));

export const useExplainSandbox = (id: string) => useProductMutation(() => productService.explainSandbox(id));
export const useStopSandbox = (id: string) => useProductMutation(() => productService.stopSandbox(id));
export const useSandboxLogs = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: ['products', id, 'sandbox-logs'] as const,
    queryFn: ({ signal }) => productService.sandboxLogs(id, signal),
    enabled,
    staleTime: 0,
  });
export const useSetTarget = (id: string) => useProductMutation((input: SetTargetRequest) => productService.setTarget(id, input));
export const useClearTarget = (id: string) => useProductMutation(() => productService.clearTarget(id));
export const useRediscover = (id: string) => useProductMutation(() => productService.rediscover(id));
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