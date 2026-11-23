import {
  Activity,
  Bot,
  Boxes,
  ClipboardCheck,
  FileText,
  FlaskConical,
  LayoutDashboard,
  Plug,
  Rocket,
  ScrollText,
  Settings,
  ShieldCheck,
  ShieldHalf,
  Users,
  Workflow,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  /** 'planned' items render a single shared "not yet available" workspace. */
  status: 'ready' | 'planned';
  group: 'workspace' | 'administration';
  summary: string;
  planned?: string[];
  /** Shown to admins only (the backend refuses others anyway). */
  adminOnly?: boolean;
}

export const NAV_GROUPS = [
  { id: 'workspace', label: 'Workspace' },
  { id: 'administration', label: 'Administration' },
] as const;

export const NAV_ITEMS: readonly NavItem[] = [
  // ── Workspace ──────────────────────────────────────────────────────────────
  {
    path: '/',
    label: 'Overview',
    icon: LayoutDashboard,
    status: 'ready',
    group: 'workspace',
    summary: 'Engineering health across products, assessments and agents.',
  },
  {
    path: '/products',
    label: 'Products',
    icon: Boxes,
    status: 'ready',
    group: 'workspace',
    summary: 'Register and manage the products AgnoGuard assesses.',
    planned: [
      'Product registry with repository, environment and risk tier',
      'Technology detection and product architecture',
      'Per-product assessment history, findings and deployments',
    ],
  },
  {
    path: '/assessments',
    label: 'Assessments',
    icon: ClipboardCheck,
    status: 'planned',
    group: 'workspace',
    summary: 'Plan, approve and review assessments end to end.',
    planned: [
      'Proposed plan with selected agents, tools and required approvals',
      'Agent and tool execution, evidence and final policy verdict',
      'AI Command: describe an assessment in plain language',
    ],
  },
  {
    path: '/agent-studio',
    label: 'Agent Studio',
    icon: Workflow,
    status: 'ready',
    group: 'workspace',
    summary: 'Design agent workflows and follow live executions.',
  },
  {
    path: '/agents',
    label: 'Agent Registry',
    icon: Bot,
    status: 'planned',
    group: 'workspace',
    summary: 'Catalogue of specialist agents and their configuration.',
    planned: [
      'Agent catalogue and specialist responsibilities',
      'Model configuration and tool permissions',
      'Agent versions, health and execution history',
    ],
  },
  {
    path: '/integrations',
    label: 'Integrations & MCP',
    icon: Plug,
    status: 'planned',
    group: 'workspace',
    summary: 'Connect testing, security and deployment tools and MCP servers.',
    planned: [
      'MCP server registry with capability discovery',
      'Tool connections and authentication status — secrets are never shown',
      'Access and permission controls per integration',
    ],
  },
  {
    path: '/testing',
    label: 'Testing',
    icon: FlaskConical,
    status: 'planned',
    group: 'workspace',
    summary: 'Test results and evidence across products.',
    planned: ['UI, browser and API testing results', 'Performance testing', 'Execution history with screenshots and evidence'],
  },
  {
    path: '/security',
    label: 'Security',
    icon: ShieldHalf,
    status: 'planned',
    group: 'workspace',
    summary: 'Vulnerabilities, findings and remediation.',
    planned: ['SAST and SCA findings', 'DAST assessments and secret detection', 'Vulnerability lifecycle, risk and remediation'],
  },
  {
    path: '/deployment',
    label: 'Deployment',
    icon: Rocket,
    status: 'planned',
    group: 'workspace',
    summary: 'Deployment readiness and release control.',
    planned: ['Deployment readiness and release pipelines', 'Approval gates and canary progress', 'Rollback management'],
  },
  {
    path: '/monitoring',
    label: 'Monitoring',
    icon: Activity,
    status: 'planned',
    group: 'workspace',
    summary: 'Application health and agent reliability.',
    planned: ['Application health, metrics and logs', 'Distributed traces and incident investigation', 'Agent and tool reliability'],
  },
  {
    path: '/reports',
    label: 'Reports',
    icon: FileText,
    status: 'planned',
    group: 'workspace',
    summary: 'Assessment reports and the evidence explorer.',
    planned: ['Assessment reports with evidence references', 'Evidence explorer', 'Trend reports across products and releases'],
  },
  // ── Administration ─────────────────────────────────────────────────────────
  {
    path: '/admin/users',
    label: 'Users',
    icon: Users,
    status: 'ready',
    group: 'administration',
    summary: 'Who can sign in, and what they can change.',
    adminOnly: true,
  },
  {
    path: '/admin/policies',
    label: 'Policies & Governance',
    icon: ShieldCheck,
    status: 'planned',
    group: 'administration',
    summary: 'Policies that decide PASS, FAIL and INCONCLUSIVE.',
    planned: ['Policy definitions and versions', 'Policy decisions with the rules that produced them'],
  },
  {
    path: '/admin/audit',
    label: 'Audit Logs',
    icon: ScrollText,
    status: 'planned',
    group: 'administration',
    summary: 'Tamper-evident record of actions and approvals.',
    planned: ['Audit trail of user, agent and approval actions', 'Export for compliance review'],
  },
  {
    path: '/settings',
    label: 'Settings',
    icon: Settings,
    status: 'ready',
    group: 'administration',
    summary: 'Workspace configuration.',
    planned: ['Workspace and organisation settings', 'Notification preferences'],
  },
];
