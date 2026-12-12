/**
 * Domain models consumed from the AgnoGuard backend (see docs/api-contract.md).
 */

export type RunStatus =
  | 'pending'
  | 'planning'
  | 'awaiting_approval'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'inconclusive';

export const RUN_STATUSES = [
  'pending',
  'planning',
  'awaiting_approval',
  'running',
  'completed',
  'failed',
  'cancelled',
  'inconclusive',
] as const satisfies readonly RunStatus[];

export const ACTIVE_RUN_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  'pending',
  'planning',
  'awaiting_approval',
  'running',
]);

export const TERMINAL_RUN_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>([
  'completed',
  'failed',
  'cancelled',
  'inconclusive',
]);

/** Final Policy Engine decision. Missing evidence or failed tools must never yield 'pass'. */
export type Verdict = 'pass' | 'fail' | 'inconclusive';

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export type AssessmentType = 'testing' | 'security' | 'deployment_readiness' | 'full';

export const ASSESSMENT_TYPE_LABELS: Record<AssessmentType, string> = {
  testing: 'Testing',
  security: 'Security',
  deployment_readiness: 'Deployment readiness',
  full: 'Full assessment',
};

export type RiskTier = 'tier_1' | 'tier_2' | 'tier_3';

export interface Product {
  id: string;
  name: string;
  productType: string;
  environment: string;
  riskTier: RiskTier;
  repositoryUrl: string | null;
  registeredAt: string;
  sourceType: 'zip' | 'github' | 'apk' | 'aab' | 'ipa';
  status: ProductStatus;
  statusDetail: string | null;
  discovery: ProductDiscovery | null;
  target: ProductTarget | null;
  /** A live URL waiting for an admin's approval. */
  pendingTarget?: { url: string; environment: TargetEnvironment } | null;
  /** Visible to admins and members only. */
  restricted?: boolean;
  capabilities: Capability[];
  /** Latest assessment: what the owner asked to check. */
  assessment: ProductAssessment | null;
  sandbox: ProductSandbox;
  /** Problems with the upload, found before any build (empty, no code, nothing to run...). */
  sourceIssues?: SourceIssue[];
  /** AI-written (or built-in rules) explanation of those problems. Advisory only. */
  intakeExplanation?: FailureExplanation | null;
}

export interface SourceIssue {
  code: string;
  title: string;
  detail: string;
  severity: 'error' | 'warning' | 'info';
}

export interface ProductSandbox {
  /** Docker can be used on this machine. */
  available: boolean;
  /** False for products with no web server (desktop apps, libraries). */
  needed: boolean;
  status: 'none' | 'building' | 'starting' | 'running' | 'failed' | 'stopped';
  detail: string | null;
  recipe: string | null;
  url: string | null;
  startedAt: string | null;
  expiresAt: string | null;
  /** Full-stack only: where the separate backend answers. */
  backendUrl?: string | null;
  /** The sandbox runs a frontend and a backend with separate logs. */
  fullStack?: boolean;
  /** AI-written explanation of the current failure. Advisory only. */
  explanation?: FailureExplanation | null;
}

export interface FailureExplanation {
  status: 'pending' | 'done' | 'failed';
  content: {
    title: string;
    cause: string;
    evidence: string | null;
    fix: string[];
    /** Who can fix it: the owner's repository, AgnoGuard, or either. */
    owner: 'repo' | 'agnoguard' | 'both';
  } | null;
  error: string | null;
  model: string | null;
}

export type CheckKey = 'ui' | 'api' | 'performance' | 'security' | 'deployment';
/** Checks that run as test runs today. */
export type RunnableCheck = 'ui' | 'api' | 'performance' | 'security' | 'deployment';
export type CheckGroup = 'testing' | 'security' | 'deployment';
export type CheckStatus = 'waiting' | 'ready' | 'running' | 'done' | 'failed' | 'blocked' | 'skipped' | 'cancelled' | 'needs-input';
export type StepStatus = 'pending' | 'active' | 'done' | 'failed' | 'blocked' | 'skipped';

export interface AssessmentCheck {
  key: CheckKey;
  label: string;
  group: CheckGroup;
  status: CheckStatus;
  reason: string | null;
  runId: string | null;
  /** Plain words for a check that did not pass cleanly: what happened, why, what to do. */
  guidance?: Guidance | null;
}

/** The one thing to do. */
export type ActionKind = 'answer' | 'settings' | 'target' | 'sandbox' | 'start-app' | 'run' | 'rerun';
export interface GuidanceAction {
  kind: ActionKind;
  label: string;
}
export interface Guidance {
  code: string;
  tone: 'info' | 'success' | 'warning' | 'danger';
  what: string;
  why: string;
  fix: string;
  action: GuidanceAction | null;
  /** waiting: needs you · problem: could not finish · blocked: could not start · na: does not apply to this app. */
  result: 'waiting' | 'problem' | 'blocked' | 'na' | 'partial';
}

/** One row of "is your app ready to test?". */
export interface ReadinessRow {
  key: string;
  label: string;
  state: 'ok' | 'pending' | 'action' | 'optional' | 'na';
  text: string;
  action: GuidanceAction | null;
}

/** One answer for the whole assessment. The verdict is the report's, never made up here. */
export interface AssessmentAnswer {
  state: 'preparing' | 'running' | 'waiting-you' | 'pass' | 'fail' | 'inconclusive' | 'checking' | 'nothing';
  tone: 'info' | 'success' | 'warning' | 'danger';
  headline: string;
  verdict: Verdict | null;
  tested: Array<{ key: CheckKey; label: string }>;
  notTested: Array<{ key: CheckKey; label: string; guidance: Guidance }>;
  action: GuidanceAction | null;
}

export interface AssessmentStep {
  key: 'fetch' | 'analyse' | 'build' | 'test' | 'report' | 'email';
  label: string;
  status: StepStatus;
  detail: string | null;
}

export interface ProductAssessment {
  id: string;
  status: 'preparing' | 'running' | 'needs-action' | 'complete';
  verdict: Verdict | null;
  ownerEmail: string;
  createdAt: string;
  checks: AssessmentCheck[];
  steps: AssessmentStep[];
  /** What is happening now, or what the user should do next. */
  next: { message: string; tone: 'info' | 'success' | 'warning' | 'danger' };
  /** Latest report. The verdict comes from fixed policy rules, never from AI. */
  report: AssessmentReport | null;
  /** Ended with "Finish now": nothing more starts by itself. */
  stopped: boolean;
  /** One step per check: order, on/off, condition. */
  workflow: WorkflowStep[];
  /** What happened, in plain words, with one verdict. */
  answer?: AssessmentAnswer | null;
  /** The same short checklist for every kind of app. */
  readiness?: ReadinessRow[];
}

export interface WorkflowStep {
  capability: CheckKey;
  label: string;
  enabled: boolean;
  options: Record<string, unknown>;
  runIf: { after: CheckKey; result: 'passed' | 'not-passed' } | null;
  /** Can't start by itself: needs your approval. */
  manual: boolean;
  state: CheckStatus;
  reason: string | null;
}

/** What is sent when saving: no label, state or reason. */
export type WorkflowStepInput = Pick<WorkflowStep, 'capability' | 'enabled' | 'options' | 'runIf'>;

export interface AssessmentReport {
  id: string;
  version: number;
  status: 'waiting' | 'queued' | 'building' | 'done' | 'failed';
  verdict: Verdict | null;
  reasons: string[];
  files: { kind: 'html' | 'pdf'; label: string; bytes: number; sha256: string }[];
  pdfError: string | null;
  error: string | null;
  createdAt: string;
  /** False when a run started after this report was built. */
  current: boolean;
}

export interface AssessmentInput {
  checks: CheckKey[];
  ownerEmail: string;
}

export type ProductStatus = 'queued' | 'processing' | 'ready' | 'failed';
export type TargetEnvironment = 'development' | 'staging' | 'production';

export interface ProductTarget {
  url: string;
  environment: TargetEnvironment;
  authorizedAt: string;
}

export interface Capability {
  key: 'ui' | 'api' | 'performance' | 'security' | 'deployment';
  label: string;
  status: 'ready' | 'needs-build' | 'needs-target' | 'needs-spec' | 'unavailable' | 'blocked';
  reason: string | null;
}

export interface ProductDiscovery {
  analyzedAt: string;
  fileCount: number;
  totalBytes: number;
  truncated: boolean;
  languages: Array<{ name: string; files: number; percent: number }>;
  frameworks: string[];
  applicationType: 'full-stack' | 'web-frontend' | 'backend-api' | 'mobile-app' | 'mobile-artifact' | 'library' | 'desktop' | 'unknown';
  hasFrontend?: boolean;
  hasBackend?: boolean;
  architectureScope?: 'full-stack' | 'frontend-only' | 'backend-only' | 'unknown';
  packageManagers: string[];
  dependencyCounts: Record<string, number>;
  startCommands: Array<{ command: string; source: string }>;
  apiSpecs: Array<{ path: string; format: string; title: string; operations: number }>;
  runtimeApiSpec: string | null;
  testConfigs: Array<{ tool: string; path: string }>;
  containerFiles: string[];
  /** A web app packed as a mobile app (Capacitor / Ionic): its web part and native projects. */
  hybrid?: HybridApp | null;
  folderTree?: string[];
  runnable: { status: 'blocked' | 'ready'; reason: string | null };
  /** What was found in the upload, confirmed by the owner before testing starts. Absent on older products. */
  preflight?: Preflight;
}

export interface HybridApp {
  framework: string;
  projectDir: string;
  webDir: string | null;
  webBuildCommand: string | null;
  hasAndroid: boolean;
  hasIos: boolean;
}

export interface AuditEntry {
  id: number;
  ts: string | null;
  actor: { id: string; name: string; email: string | null; kind: 'user' | 'system' };
  action: string;
  category: string;
  target: { type: string | null; id: string | null; label: string | null };
  details: Record<string, unknown> | null;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
  /** The kinds of entries that exist, for the category filter. */
  categories: string[];
  limit: number;
  offset: number;
}

export interface AuditQuery {
  q?: string;
  category?: string;
  source?: string;
  limit?: number;
  offset?: number;
}

export interface Preflight {
  hybrid?: HybridApp | null;
  frameworks: string[];
  languages: string[];
  entryPoints: string[];
  containerFiles: string[];
  skipped: Array<{ path: string; files: number; megabytes: number }>;
  skippedTotal: number;
  secretFiles: string[];
  secretFilesTotal: number;
  /** How the secret files were found (by name only), as written by the backend. */
  secretsChecked: string;
  confirmed: boolean;
}

export interface RegisterGithubRequest extends AssessmentInput {
  repositoryUrl: string;
  name?: string;
  environment: TargetEnvironment;
  riskTier: RiskTier;
}

export interface SetTargetRequest {
  url: string;
  environment: TargetEnvironment;
  authorized: boolean;
}

export type TestRunStatus = 'queued' | 'running' | 'completed' | 'error' | 'blocked' | 'cancelled' | 'needs-input';
export type TestResultStatus = 'passed' | 'failed' | 'error' | 'blocked' | 'unsupported' | 'inconclusive' | 'skipped';

export interface TestArtifact {
  name: string;
  kind: string;
  label: string;
  bytes: number;
  sha256: string;
}

export interface TestRun {
  id: string;
  productId: string;
  assessmentId: string | null;
  capability: Capability['key'];
  status: TestRunStatus;
  statusDetail: string | null;
  targetUrl: string;
  options: Record<string, unknown>;
  approvedBy: string | null;
  tool: string | null;
  toolVersion: string | null;
  summary: Record<string, unknown> | null;
  metrics: Record<string, unknown> | null;
  artifacts: TestArtifact[];
  error: string | null;
  /** While status is "needs-input": what the app asked for. Never holds secrets. */
  pause: RunPause | null;
  /** Plain words for a run that could not start, could not finish or is waiting. */
  guidance?: Guidance | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
}

/** A check that stopped because the app asked for something only the owner has (a sign-in, a code). */
export interface RunPause {
  need?: {
    kind: 'login' | 'otp' | 'captcha' | 'social-login' | 'phone-login' | 'otp-login' | 'app-screen';
    /** What to do when there is nothing to type (a CAPTCHA, a sign-in through another company). */
    help?: string | null;
    label: string;
    reason: string;
    path: string;
    stage: 'crawl' | 'sign-in';
    fields: Array<{ name: string; label: string; secret: boolean }>;
    pagesDone: number;
    pagesWaiting: number;
  };
  attempts?: number;
}

export interface RunInputRequest {
  action: 'provide' | 'use-saved' | 'skip';
  values?: Record<string, string>;
  /** Keep a provided sign-in as the product's test login. */
  save?: boolean;
}

/** The live view of a sandbox build. */
export interface SandboxActivity {
  status: ProductSandbox["status"];
  detail: string | null;
  recipe: string | null;
  steps: { at: string; text: string }[];
  log: string;
  /** Lines folded out of the log, by kind (download progress, package warnings). */
  hidden: Record<string, number>;
  /** Where the build stands: current step, time used against the limit, and how long it has been quiet. */
  progress: {
    elapsedSeconds: number;
    limitSeconds: number;
    quietSeconds: number | null;
    step: { index: number; total: number; title: string; label: string | null } | null;
  } | null;
}

/** A run in a list across products. */
export interface TestRunRow extends TestRun {
  productName: string;
}

export interface TestResult {
  id: string;
  name: string;
  capability: string;
  status: TestResultStatus;
  severity: Severity | null;
  code: string | null;
  description: string | null;
  expected: string | null;
  actual: string | null;
  reproduction: string | null;
  evidence: string[];
  screenshot: string | null;
  error: string | null;
  durationMs: number | null;
  toolVersion: string | null;
  executedAt: string;
}

export interface TestRunDetail extends TestRun {
  results: TestResult[];
}

export interface StartRunRequest {
  capability: Capability['key'];
  options: Record<string, unknown>;
  approved: boolean;
}

export interface ProductSetting {
  scope: 'app' | 'test' | 'login';
  name: string;
  secret: boolean;
  value: string | null;
  hint: string | null;
  updatedAt: string;
}

export interface ProductSettings {
  items: ProductSetting[];
  suggested: string[];
  restartNeeded: boolean;
  /** The test-login fields (scope "login"), from the backend. */
  loginFields?: Array<{ name: string; description: string }>;
}

/** Settings from backend/.env. Secrets appear only as set / not set. */
export interface AppConfig {
  maxUploadMb: number;
  /** File types the upload accepts, from the backend (e.g. "zip"). */
  uploadFormats: string[];
  maxExtractedMb: number;
  maxFiles: number;
  githubTokenSet: boolean;
  sandboxMemory: string;
  sandboxCpus: string;
  sandboxTtlMinutes: number;
  sandboxBuildTimeoutS: number;
  sandboxAutostart: boolean;
  autoRunChecks: boolean;
  autoApiSeconds: number;
  autoPerfUsers: number;
  autoPerfSeconds: number;
}

export interface AiSettings {
  provider: 'openrouter' | 'anthropic' | 'ollama';
  providers?: Array<{ id: string; label: string }>;
  model: string;
  configured: boolean;
  keyHint: string | null;
  verified: boolean | null;
  updatedAt: string | null;
}

export interface Assessment {
  id: string;
  productId: string;
  productName: string;
  assessmentType: AssessmentType;
  status: RunStatus;
  createdAt: string;
  startedAt: string | null;
  completedAt: string | null;
  verdict: Verdict | null;
}

export type AgentCategory = 'planning' | 'testing' | 'security' | 'deployment' | 'monitoring';
export type AgentOrganization = 'qa' | 'security' | 'devops';
export type AgentDevelopmentStatus = 'PLANNED' | 'IN_DEVELOPMENT' | 'IMPLEMENTED' | 'TESTING' | 'VERIFIED';
export type AgentRuntimeBadgeStatus = 'ENABLED' | 'DISABLED' | 'RUNNING' | 'IDLE' | 'FAILED' | 'UNAVAILABLE' | 'UNKNOWN';
export type AgentRuntimeState = 'idle' | 'running' | 'disabled' | 'unhealthy';

export interface AgentSummary {
  id: string;
  name: string;
  category: AgentCategory;
  organization?: AgentOrganization;
  state: AgentRuntimeState;
  developmentStatus?: AgentDevelopmentStatus | string;
  runtimeStatus?: AgentRuntimeBadgeStatus | string;
  critical?: boolean;
  role?: string;
  provider?: string | null;
  /** Built and switched on in its configuration (it may still need an AI key to run). */
  enabled?: boolean;
  /** Created in Agent Studio. */
  custom?: boolean;
  assignedModel?: string | null;
  assignedTools?: string[];
  currentObjective: string | null;
  assessmentId: string | null;
  productName: string | null;
  startedAt: string | null;
  lastEvent: string | null;
  /** False: planned, nothing runs it yet. */
  built?: boolean;
  /** False: it works inside checks but can't be started on its own (GET /agents/{id} agrees). */
  runnable?: boolean;
  usesAi?: boolean;
  summary?: string;
  /** The one rule it always follows. */
  rule?: string;
  systemPrompt?: string;
  defaultSystemPrompt?: string;
  /** The AWS service the pattern comes from. */
  inspiredBy?: string | null;
  /** Which kinds of product it works on, as platform ids from GET /agents (e.g. "web", "mobile"). */
  platforms?: string[];
}

/** A kind of product agents work on. The list and labels come from the backend (GET /agents). */
export interface AgentPlatform {
  id: string;
  label: string;
}

/** One turn of a connection-check chat with an agent. */
export interface AgentChatTurn {
  role: 'user' | 'assistant';
  content: string;
}

/** The answer of POST /agents/{id}/chat. A failed model call is `ok: false` with the reason. */
export interface AgentChatReply {
  ok: boolean;
  reply: string | null;
  error: string | null;
  provider: string;
  model: string;
  latencyMs: number;
  promptTokens?: number;
  completionTokens?: number;
}

/** Agent runs: what the backend reports (snake_case on the wire, mapped in services). Output is advisory. */
export type AgentRunStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'timed_out';

export interface AgentRunRow {
  id: string;
  agentId: string;
  agentName: string;
  productId: string | null;
  productName: string | null;
  status: AgentRunStatus;
  statusDetail: string | null;
  summary: string | null;
  errorCode: string | null;
  error: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  /** Only once it has finished. */
  durationMs: number | null;
}

export interface AgentRunDetail extends AgentRunRow {
  canCancel: boolean;
  assessmentId: string | null;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  provider: string | null;
  model: string | null;
  promptTokens: number;
  completionTokens: number;
  totalCostUsd: number;
}

export interface AgentToolCall {
  id: string;
  toolName: string;
  arguments: Record<string, unknown>;
  output: Record<string, unknown> | null;
  status: string;
  error: string | null;
  durationMs: number;
  executedAt: string;
}

/** One agent as GET /agents/{id} describes it, with the input it takes (a JSON schema). */
export interface AgentInfo {
  id: string;
  name: string;
  runnable: boolean;
  usesAi: boolean;
  inputSchema: Record<string, unknown> | null;
}

/** The saved configuration of one agent (admin only). `parameters` is kept as is: no agent reads it yet. */
export type AgentProvider = 'anthropic' | 'openrouter' | 'ollama';
export interface AgentConfig {
  agentId: string;
  productId: string | null;
  /** False: nothing saved yet, these are the defaults. */
  saved: boolean;
  enabled: boolean;
  providerOverride: AgentProvider | null;
  modelOverride: string | null;
  temperature: number | null;
  maxTokens: number;
  timeoutS: number;
  systemPrompt?: string;
  defaultSystemPrompt?: string;
  parameters: Record<string, unknown>;
  updatedAt: string | null;
}

export interface Finding {
  id: string;
  title: string;
  severity: Severity;
  status: 'open' | 'resolved' | 'accepted_risk';
  productId: string;
  productName: string;
  assessmentId: string;
  source: string;
  detectedAt: string;
  /** Proof from the tool. Present on findings from real runs. */
  runId?: string;
  capability?: string;
  code?: string | null;
  description?: string | null;
  expected?: string | null;
  actual?: string | null;
  reproduction?: string | null;
}

export interface FindingsPage {
  items: Finding[];
  /** Total open findings across all pages, when the backend reports it. */
  total: number;
}

export type ComponentHealth = 'operational' | 'degraded' | 'down' | 'unknown';

export interface PlatformComponentStatus {
  id: string;
  name: string;
  health: ComponentHealth;
  detail: string | null;
  checkedAt: string | null;
}

export interface CurrentUser {
  id: string;
  displayName: string;
  email: string | null;
  organizationName: string | null;
  roles: string[];
}

/** admin: everything + users · tester: add products, run checks · viewer: read only. */
export type Role = 'admin' | 'tester' | 'viewer';

export interface AuthStatus {
  /** No users yet: the first person creates the admin account. */
  setupNeeded: boolean;
  user: CurrentUser | null;
  ssoEnabled?: boolean;
}

export interface AppUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  active: boolean;
  createdAt: string;
  lastLoginAt: string | null;
}

export interface ListResponse<T> {
  items: T[];
  total?: number;
}

export type PlanStatus = 'drafting' | 'ready' | 'running' | 'done' | 'failed' | 'cancelled';
export type PlanItemStatus = 'planned' | 'running' | 'done' | 'failed' | 'blocked' | 'skipped' | 'cancelled';

export interface TestPlanItem {
  id: string;
  capability: Capability['key'];
  title: string;
  why: string;
  options: Record<string, unknown>;
  needsApproval: boolean;
  status: PlanItemStatus;
  detail: string | null;
  runId: string | null;
  failed: number | null;
}

/** A testing plan the AI wrote from a request in plain language. */
export interface TestPlan {
  id: string;
  productId: string;
  request: string;
  status: PlanStatus;
  summary: string | null;
  items: TestPlanItem[];
  notPlanned: Array<{ what: string; why: string }>;
  error: string | null;
  model: string | null;
  needsApproval: boolean;
  approvedBy: string | null;
  createdAt: string;
}
export interface RunCheck {
  target: 'android' | 'docker';
  ok: boolean;
  checks: Array<{ id: string; name: string; ok: boolean; blocking: boolean; detail: string; fix: string }>;
}
