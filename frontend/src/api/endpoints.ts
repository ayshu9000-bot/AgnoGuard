/**
 * PROPOSED API CONTRACT — every backend path the UI uses lives here.
 *
 * No AgnoGuard backend was available when this frontend was created, so these paths
 * are a proposal (see docs/api-contract.md). When the real backend is connected,
 * reconcile the paths here; components never hard-code URLs.
 */
const seg = (value: string) => encodeURIComponent(value);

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
  products: '/products',
  product: (id: string) => `/products/${seg(id)}`,
  productZip: '/products/zip',
  productGithub: '/products/github',
  productTarget: (id: string) => `/products/${seg(id)}/target`,
  productRediscover: (id: string) => `/products/${seg(id)}/rediscover`,
  productRuns: (id: string) => `/products/${seg(id)}/test-runs`,
  productAssessments: (id: string) => `/products/${seg(id)}/assessments`,
  productSettings: (id: string) => `/products/${seg(id)}/settings`,
  productSetting: (id: string, scope: string, name: string) => `/products/${seg(id)}/settings/${seg(scope)}/${seg(name)}`,
  productSandbox: (id: string) => `/products/${seg(id)}/sandbox`,
  productSandboxLogs: (id: string) => `/products/${seg(id)}/sandbox/logs`,
  productSandboxExplain: (id: string) => `/products/${seg(id)}/sandbox/explain`,
  productPlans: (id: string) => `/products/${seg(id)}/plans`,
  plan: (id: string) => `/plans/${seg(id)}`,
  planRun: (id: string) => `/plans/${seg(id)}/run`,
  planCancel: (id: string) => `/plans/${seg(id)}/cancel`,
  testRun: (id: string) => `/test-runs/${seg(id)}`,
  testRunCancel: (id: string) => `/test-runs/${seg(id)}/cancel`,
  testRunArtifact: (id: string, name: string) => `/test-runs/${seg(id)}/artifacts/${seg(name)}`,
  aiSettings: '/settings/ai',
  aiSettingsTest: '/settings/ai/test',
  config: '/settings/config',
  assessments: '/assessments',
  assessment: (id: string) => `/assessments/${seg(id)}`,
  assessmentWorkflow: (id: string) => `/assessments/${seg(id)}/workflow`,
  assessmentFinish: (id: string) => `/assessments/${seg(id)}/finish`,
  assessmentReport: (id: string) => `/assessments/${seg(id)}/report`,
  reportFile: (id: string, kind: 'html' | 'pdf') => `/reports/${seg(id)}/${kind}`,
  /** Server-Sent Events stream of execution events for one assessment. */
  assessmentEvents: (id: string) => `/assessments/${seg(id)}/events`,
  agents: '/agents',
  findings: (params: { status?: string; limit?: number }) => {
    const query = new URLSearchParams();
    if (params.status) query.set('status', params.status);
    if (params.limit) query.set('limit', String(params.limit));
    const qs = query.toString();
    return qs ? `/findings?${qs}` : '/findings';
  },
  workflow: (id: string) => `/workflows/${seg(id)}`,
} as const;
