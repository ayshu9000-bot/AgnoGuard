import { Building2, FileText, FlaskConical, LayoutDashboard, Boxes, Rocket, Settings, ShieldHalf, Users, Workflow, Bot, type LucideIcon } from 'lucide-react';

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  group: 'workspace' | 'administration';
  /** Shown to admins only (the backend refuses others anyway). */
  adminOnly?: boolean;
}

export const NAV_GROUPS = [
  { id: 'workspace', label: 'Workspace' },
  { id: 'administration', label: 'Administration' },
] as const;

/** Only pages that work. */
export const NAV_ITEMS: readonly NavItem[] = [
  { path: '/', label: 'Overview', icon: LayoutDashboard, group: 'workspace' },
  { path: '/products', label: 'Products', icon: Boxes, group: 'workspace' },
  { path: '/testing', label: 'Testing', icon: FlaskConical, group: 'workspace' },
  { path: '/security', label: 'Security', icon: ShieldHalf, group: 'workspace' },
  { path: '/deployment', label: 'Deployment', icon: Rocket, group: 'workspace' },
  { path: '/reports', label: 'Reports', icon: FileText, group: 'workspace' },
  { path: '/agent-command-center', label: 'Agent Command Center', icon: Bot, group: 'workspace' },
  { path: '/organizations', label: 'Organizations', icon: Building2, group: 'workspace' },
  { path: '/agent-studio', label: 'Agent Studio', icon: Workflow, group: 'workspace' },
  { path: '/admin/users', label: 'Users', icon: Users, group: 'administration', adminOnly: true },
  { path: '/settings', label: 'Settings', icon: Settings, group: 'administration' },
];
