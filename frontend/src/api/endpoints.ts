/** Every backend path the UI uses. Components never hard-code URLs (see docs/api-contract.md). */
import type { AuditQuery } from '@/types/domain';

const seg = (value: string) => encodeURIComponent(value);

/** The audit log's filters as a query string (empty filters are left out). */
function auditParams(params: AuditQuery | undefined, paged: boolean): string {
  const p = new URLSearchParams();
  if (params?.q) p.set('q', params.q);
  if (params?.category) p.set('category', params.category);
  if (params?.source) p.set('source', params.source);
  if (paged && params?.limit) p.set('limit', String(params.limit));
  if (paged && params?.offset) p.set('offset', String(params.offset));
  return p.size ? `?${p}` : '';
}

export const endpoints = {
  currentUser: '/me',
  authStatus: '/auth/status',
  authSetup: '/auth/setup',
  authLogin: '/auth/login',
  authLogout: '/auth/logout',
  authPassword: '/auth/password',
  users: '/users',
  user: (id: string) => `/users/${seg(id)}`,
  platformStatus: '/platform/status',
  runtime: '/runtime',
  products: '/products',
  product: (id: string) => `/products/${seg(id)}`,
  productZip: '/products/zip',
  productGithub: '/products/github',
  productTarget: (id: string) => `/products/${seg(id)}/target`,
  productRediscover: (id: string) => `/products/${seg(id)}/rediscover`,
  productConfirm: (id: string) => `/products/${seg(id)}/confirm`,
  productRuns: (id: string) => `/products/${seg(id)}/test-runs`,
  productAssessments: (id: string) => `/products/${seg(id)}/assessments`,
  productRunCheck: (id: string) => `/products/${seg(id)}/run-check`,
  productSettings: (id: string) => `/products/${seg(id)}/settings`,
  productSetting: (id: string, scope: string, name: string) => `/products/${seg(id)}/settings/${seg(scope)}/${seg(name)}`,
  productSandbox: (id: string) => `/products/${seg(id)}/sandbox`,
  productSandboxLogs: (id: string, stream: 'all' | 'frontend' | 'backend' = 'all') =>
    stream === 'all' ? `/products/${seg(id)}/sandbox/logs` : `/products/${seg(id)}/sandbox/logs?stream=${stream}`,
  agent: (id: string) => `/agents/${seg(id)}`,
  agentRuns: (id: string) => `/agents/${seg(id)}/runs`,
  agentVersions: (id: string) => `/agents/${seg(id)}/versions`,
  agentVersion: (id: string, version: number) => `/agents/${seg(id)}/versions/${version}`,
  assessmentAgents: (assessmentId: string) => `/assessments/${seg(assessmentId)}/agents`,
  agentRunList: (q: { agentId?: string; productId?: string; status?: string; limit?: number }) => {
    const p = new URLSearchParams();
    if (q.agentId) p.set('agent_id', q.agentId);
    if (q.productId) p.set('product_id', q.productId);
    if (q.status) p.set('status', q.status);
    if (q.limit) p.set('limit', String(q.limit));
    return p.size ? `/agent-runs?${p}` : '/agent-runs';
  },
  agentRun: (id: string) => `/agent-runs/${seg(id)}`,
  agentRunTools: (id: string) => `/agent-runs/${seg(id)}/tools`,
  agentRunCancel: (id: string) => `/agent-runs/${seg(id)}/cancel`,
  agentChat: (id: string) => `/agents/${seg(id)}/chat`,
  agentConfig: (id: string, productId?: string | null) => `/agents/${seg(id)}/config${productId ? `?product_id=${seg(productId)}` : ''}`,
  productSandboxActivity: (id: string, full = false) => `/products/${seg(id)}/sandbox/activity${full ? '?full=true' : ''}`,
  productSandboxExplain: (id: string) => `/products/${seg(id)}/sandbox/explain`,
  productSourceExplain: (id: string) => `/products/${seg(id)}/source/explain`,
  productPlans: (id: string) => `/products/${seg(id)}/plans`,
  plan: (id: string) => `/plans/${seg(id)}`,
  planRun: (id: string) => `/plans/${seg(id)}/run`,
  planCancel: (id: string) => `/plans/${seg(id)}/cancel`,
  testRuns: (capability?: string) => (capability ? `/test-runs?capability=${seg(capability)}` : '/test-runs'),
  testRun: (id: string) => `/test-runs/${seg(id)}`,
  testRunCancel: (id: string) => `/test-runs/${seg(id)}/cancel`,
  testRunInput: (id: string) => `/test-runs/${seg(id)}/input`,
  testRunArtifact: (id: string, name: string) => `/test-runs/${seg(id)}/artifacts/${seg(name)}`,
  aiSettings: '/settings/ai',
  aiSettingsTest: '/settings/ai/test',
  assistantContext: '/assistant/context',
  assistantChat: '/assistant/chat',
  config: '/settings/config',
  assessments: '/assessments',
  assessmentWorkflow: (id: string) => `/assessments/${seg(id)}/workflow`,
  assessmentToolLogs: (id: string) => `/assessments/${seg(id)}/tool-logs`,
  assessmentAutonomous: (id: string) => `/assessments/${seg(id)}/autonomous`,
  assessmentAutonomousEvents: (id: string, afterSeq: number) => `/assessments/${seg(id)}/autonomous/events?after_seq=${afterSeq}`,
  assessmentAutonomousApprove: (id: string) => `/assessments/${seg(id)}/autonomous/approve`,
  assessmentAutonomousCancel: (id: string) => `/assessments/${seg(id)}/autonomous/cancel`,
  assessmentFinish: (id: string) => `/assessments/${seg(id)}/finish`,
  assessmentReport: (id: string) => `/assessments/${seg(id)}/report`,
  reportFile: (id: string, kind: 'html' | 'pdf' | 'csv') => `/reports/${seg(id)}/${kind}`,
  /** Server-Sent Events stream of execution events for one assessment. */
  assessmentEvents: (id: string) => `/assessments/${seg(id)}/events`,
  agents: '/agents',
  agentCommandCenterOverview: '/agent-command-center/overview',
  agentTemplates: '/agent-templates',
  credentialRefs: '/credential-refs',
  toolsCatalog: '/tools',
  customAgents: '/custom-agents',
  customAgent: (id: string) => `/custom-agents/${seg(id)}`,
  customAgentPublish: (id: string) => `/custom-agents/${seg(id)}/publish`,
  customAgentVersions: (id: string) => `/custom-agents/${seg(id)}/versions`,
  customAgentRollback: (id: string, version: number) => `/custom-agents/${seg(id)}/rollback/${version}`,
  customAgentPlayground: (id: string) => `/custom-agents/${seg(id)}/playground`,
  auditLogs: (params?: { action?: string; targetId?: string; limit?: number }) => {
    const p = new URLSearchParams();
    if (params?.action) p.set('action', params.action);
    if (params?.targetId) p.set('target_id', params.targetId);
    if (params?.limit) p.set('limit', String(params.limit));
    return p.size ? `/audit-logs?${p}` : '/audit-logs';
  },
  audit: (params?: AuditQuery) => `/audit${auditParams(params, true)}`,
  auditExport: (params?: AuditQuery) => `/audit/export${auditParams(params, false)}`,
  deploymentOptions: '/deployments/options',
  deploymentPlan: '/deployments/plan',
  deploymentApprove: '/deployments/approve',
  deploymentExecute: '/deployments/execute',
  deployment: (id: string) => `/deployments/${seg(id)}`,
  productDeployments: (productId: string) => `/deployments/product/${seg(productId)}`,
  deploymentRollback: (id: string) => `/deployments/${seg(id)}/rollback`,
  deploymentHealth: (id: string) => `/deployments/${seg(id)}/health`,
  systemProcessLogs: (target: 'backend' | 'frontend') => `/system/process-logs?target=${target}`,
  findings: (params: { status?: string; limit?: number; productId?: string }) => {
    const query = new URLSearchParams();
    if (params.productId) query.set('productId', params.productId);
    if (params.status) query.set('status', params.status);
    if (params.limit) query.set('limit', String(params.limit));
    const qs = query.toString();
    return qs ? `/findings?${qs}` : '/findings';
  },
} as const;
