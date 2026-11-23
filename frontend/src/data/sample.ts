/**
 * ─────────────────────────────────────────────────────────────────────────────
 *  DEVELOPMENT SAMPLE DATA — NOT OPERATIONAL DATA
 * ─────────────────────────────────────────────────────────────────────────────
 * Used only when VITE_ENABLE_SAMPLE_DATA=true in a development build AND no
 * backend is configured (see src/api/services.ts). Every record is prefixed
 * "Sample" / "SMP-" and the UI shows a "Development sample data" label wherever
 * it is rendered, so it can never be mistaken for real results.
 */
import type {
  AgentSummary,
  Assessment,
  CurrentUser,
  Finding,
  PlatformComponentStatus,
  Product,
} from '@/types/domain';

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

const SAMPLE_PRODUCT_STATE = {
  sourceType: 'github',
  status: 'ready',
  statusDetail: null,
  discovery: null,
  target: null,
  assessment: null,
  sandbox: { available: false, needed: true, status: 'none', detail: null, recipe: null, url: null, startedAt: null, expiresAt: null },
} as const satisfies Partial<Product>;

export const SAMPLE_PRODUCTS: Product[] = [
  {
    id: 'sample-payments',
    name: 'Sample · Payments API',
    productType: 'Backend service',
    environment: 'staging',
    riskTier: 'tier_1',
    repositoryUrl: 'https://git.example.com/sample/payments-api',
    registeredAt: minutesAgo(60 * 24 * 40),
    ...SAMPLE_PRODUCT_STATE,
    capabilities: [],
  },
  {
    id: 'sample-portal',
    name: 'Sample · Customer Portal',
    productType: 'Web application',
    environment: 'production',
    riskTier: 'tier_2',
    repositoryUrl: 'https://git.example.com/sample/customer-portal',
    registeredAt: minutesAgo(60 * 24 * 21),
    ...SAMPLE_PRODUCT_STATE,
    capabilities: [],
  },
  {
    id: 'sample-ingest',
    name: 'Sample · Data Ingestion',
    productType: 'Data pipeline',
    environment: 'development',
    riskTier: 'tier_3',
    repositoryUrl: null,
    registeredAt: minutesAgo(60 * 24 * 5),
    ...SAMPLE_PRODUCT_STATE,
    capabilities: [],
  },
];

export const SAMPLE_ASSESSMENTS: Assessment[] = [
  {
    id: 'SMP-1042',
    productId: 'sample-payments',
    productName: 'Sample · Payments API',
    assessmentType: 'full',
    status: 'running',
    createdAt: minutesAgo(14),
    startedAt: minutesAgo(12),
    completedAt: null,
    verdict: null,
  },
  {
    id: 'SMP-1041',
    productId: 'sample-portal',
    productName: 'Sample · Customer Portal',
    assessmentType: 'security',
    status: 'awaiting_approval',
    createdAt: minutesAgo(36),
    startedAt: minutesAgo(35),
    completedAt: null,
    verdict: null,
  },
  {
    id: 'SMP-1040',
    productId: 'sample-payments',
    productName: 'Sample · Payments API',
    assessmentType: 'testing',
    status: 'completed',
    createdAt: minutesAgo(190),
    startedAt: minutesAgo(188),
    completedAt: minutesAgo(161),
    verdict: 'pass',
  },
  {
    id: 'SMP-1039',
    productId: 'sample-portal',
    productName: 'Sample · Customer Portal',
    assessmentType: 'deployment_readiness',
    status: 'completed',
    createdAt: minutesAgo(60 * 6),
    startedAt: minutesAgo(60 * 6 - 1),
    completedAt: minutesAgo(60 * 5 - 20),
    verdict: 'fail',
  },
  {
    id: 'SMP-1038',
    productId: 'sample-ingest',
    productName: 'Sample · Data Ingestion',
    assessmentType: 'security',
    status: 'failed',
    createdAt: minutesAgo(60 * 26),
    startedAt: minutesAgo(60 * 26 - 2),
    completedAt: minutesAgo(60 * 25),
    verdict: 'inconclusive',
  },
];

export const SAMPLE_AGENTS: AgentSummary[] = [
  {
    id: 'sample-agent-planning',
    name: 'Planning Agent',
    category: 'planning',
    state: 'idle',
    currentObjective: null,
    assessmentId: null,
    productName: null,
    startedAt: null,
    lastEvent: 'Plan for SMP-1042 approved',
  },
  {
    id: 'sample-agent-testing',
    name: 'Testing Agent',
    category: 'testing',
    state: 'running',
    currentObjective: 'Run regression suite against staging build',
    assessmentId: 'SMP-1042',
    productName: 'Sample · Payments API',
    startedAt: minutesAgo(9),
    lastEvent: 'unit-test-runner: 318 of 412 tests complete',
  },
  {
    id: 'sample-agent-security',
    name: 'Security Agent',
    category: 'security',
    state: 'running',
    currentObjective: 'Static analysis and dependency audit',
    assessmentId: 'SMP-1042',
    productName: 'Sample · Payments API',
    startedAt: minutesAgo(9),
    lastEvent: 'sast-scanner started',
  },
  {
    id: 'sample-agent-deployment',
    name: 'Deployment Agent',
    category: 'deployment',
    state: 'idle',
    currentObjective: null,
    assessmentId: null,
    productName: null,
    startedAt: null,
    lastEvent: null,
  },
  {
    id: 'sample-agent-monitoring',
    name: 'Monitoring Agent',
    category: 'monitoring',
    state: 'disabled',
    currentObjective: null,
    assessmentId: null,
    productName: null,
    startedAt: null,
    lastEvent: null,
  },
];

export const SAMPLE_FINDINGS: Finding[] = [
  {
    id: 'SMP-F-311',
    title: 'Sample: SQL query built from unvalidated request parameter',
    severity: 'high',
    status: 'open',
    productId: 'sample-portal',
    productName: 'Sample · Customer Portal',
    assessmentId: 'SMP-1039',
    source: 'sast-scanner',
    detectedAt: minutesAgo(60 * 5 - 40),
  },
  {
    id: 'SMP-F-310',
    title: 'Sample: Outdated TLS library with known CVE',
    severity: 'critical',
    status: 'open',
    productId: 'sample-portal',
    productName: 'Sample · Customer Portal',
    assessmentId: 'SMP-1039',
    source: 'dependency-scanner',
    detectedAt: minutesAgo(60 * 5 - 45),
  },
  {
    id: 'SMP-F-305',
    title: 'Sample: Session cookie missing SameSite attribute',
    severity: 'medium',
    status: 'open',
    productId: 'sample-portal',
    productName: 'Sample · Customer Portal',
    assessmentId: 'SMP-1039',
    source: 'dast-scanner',
    detectedAt: minutesAgo(60 * 5 - 50),
  },
  {
    id: 'SMP-F-297',
    title: 'Sample: Verbose stack traces returned on 500 errors',
    severity: 'low',
    status: 'open',
    productId: 'sample-payments',
    productName: 'Sample · Payments API',
    assessmentId: 'SMP-1040',
    source: 'dast-scanner',
    detectedAt: minutesAgo(170),
  },
];

export const SAMPLE_PLATFORM_STATUS: PlatformComponentStatus[] = [
  { id: 'api', name: 'AgnoGuard API', health: 'operational', detail: null, checkedAt: minutesAgo(1) },
  { id: 'orchestrator', name: 'Orchestrator', health: 'operational', detail: null, checkedAt: minutesAgo(1) },
  {
    id: 'adapters',
    name: 'Adapter framework',
    health: 'degraded',
    detail: 'Sample: 1 of 6 tool adapters unreachable',
    checkedAt: minutesAgo(1),
  },
  { id: 'evidence', name: 'Evidence store', health: 'operational', detail: null, checkedAt: minutesAgo(1) },
  { id: 'policy', name: 'Policy engine', health: 'operational', detail: null, checkedAt: minutesAgo(1) },
];

export const SAMPLE_USER: CurrentUser = {
  id: 'sample-user',
  displayName: 'Sample User',
  email: null,
  organizationName: 'Sample workspace',
  roles: ['viewer'],
};
