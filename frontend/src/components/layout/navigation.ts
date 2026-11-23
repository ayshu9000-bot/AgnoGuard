import { Boxes, House, Settings, Users, type LucideIcon } from 'lucide-react';

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  group: 'main' | 'admin';
  /** Shown to admins only (the backend refuses others anyway). */
  adminOnly?: boolean;
}

export const NAV_GROUPS = [
  { id: 'main', label: null },
  { id: 'admin', label: 'Admin' },
] as const;

/** Only pages that work. Nothing "coming soon". */
export const NAV_ITEMS: readonly NavItem[] = [
  { path: '/', label: 'Home', icon: House, group: 'main' },
  { path: '/products', label: 'Products', icon: Boxes, group: 'main' },
  { path: '/admin/users', label: 'Users', icon: Users, group: 'admin', adminOnly: true },
  { path: '/settings', label: 'Settings', icon: Settings, group: 'admin' },
];
