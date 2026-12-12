import { Building2, FileText, FlaskConical, LayoutDashboard, Boxes, Rocket, ScrollText, Settings, ShieldHalf, Users, Workflow, Bot, Wrench, PackageCheck, type LucideIcon } from 'lucide-react';

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  group: 'workspace' | 'testing' | 'agents' | 'administration';
  /** Shown to admins only (the backend refuses others anyway). */
  adminOnly?: boolean;
}

export const NAV_GROUPS = [
  { id: 'workspace', label: 'Workspace' },
  { id: 'testing', label: 'Test runs' },
  { id: 'agents', label: 'AI Agents' },
  { id: 'administration', label: 'Administration' },
] as const;

/** Only pages that work. */
export const NAV_ITEMS: readonly NavItem[] = [
  { path: '/', label: 'Overview', icon: LayoutDashboard, group: 'workspace' },
  { path: '/products', label: 'Products', icon: Boxes, group: 'workspace' },
  { path: '/testing', label: 'Testing', icon: FlaskConical, group: 'testing' },
  { path: '/security', label: 'Security', icon: ShieldHalf, group: 'testing' },
  { path: '/workbench', label: 'Workbench', icon: Wrench, group: 'testing' },
  { path: '/deployment', label: 'Deployment', icon: Rocket, group: 'testing' },
  { path: '/release', label: 'Release', icon: PackageCheck, group: 'workspace' },
  { path: '/reports', label: 'Reports', icon: FileText, group: 'workspace' },
  { path: '/agent-command-center', label: 'Command Center', icon: Bot, group: 'agents' },
  { path: '/organizations', label: 'Organizations', icon: Building2, group: 'agents' },
  { path: '/agent-studio', label: 'Agent Studio', icon: Workflow, group: 'agents' },
  { path: '/admin/users', label: 'Users', icon: Users, group: 'administration', adminOnly: true },
  { path: '/audit-log', label: 'Audit log', icon: ScrollText, group: 'administration', adminOnly: true },
  { path: '/settings', label: 'Settings', icon: Settings, group: 'administration' },
];
