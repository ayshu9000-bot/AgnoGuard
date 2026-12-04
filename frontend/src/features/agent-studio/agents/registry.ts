import type { BadgeTone } from '@/components/ui/badge';
import type {
  AgentCategory,
  AgentDevelopmentStatus,
  AgentOrganization,
  AgentRuntimeBadgeStatus,
  AgentSummary,
} from '@/types/domain';

export type Availability = 'available' | 'disabled' | 'planned';

export const AVAILABILITY: Record<Availability, { label: string; tone: BadgeTone }> = {
  available: { label: 'Available', tone: 'success' },
  disabled: { label: 'Disabled', tone: 'warning' },
  planned: { label: 'Planned', tone: 'neutral' },
};

const ORDER: Record<Availability, number> = { available: 0, disabled: 1, planned: 2 };

export const CATEGORY_LABELS: Record<AgentCategory, string> = {
  planning: 'Planning',
  testing: 'Testing',
  security: 'Security',
  deployment: 'Deployment',
  monitoring: 'Monitoring',
};

export const ORGANIZATION_LABELS: Record<AgentOrganization, string> = {
  qa: 'AI Testing',
  security: 'AI Security',
  devops: 'AI DevOps',
};

export const DEV_STATUS_TONE: Record<AgentDevelopmentStatus, BadgeTone> = {
  PLANNED: 'neutral',
  IN_DEVELOPMENT: 'info',
  IMPLEMENTED: 'info',
  TESTING: 'warning',
  VERIFIED: 'success',
};

export const RUNTIME_STATUS_TONE: Record<AgentRuntimeBadgeStatus, BadgeTone> = {
  ENABLED: 'success',
  DISABLED: 'warning',
  RUNNING: 'info',
  IDLE: 'success',
  FAILED: 'danger',
  UNAVAILABLE: 'neutral',
  UNKNOWN: 'neutral',
};

export function normalizeDevStatus(val?: string | null): AgentDevelopmentStatus | null {
  if (!val) return null;
  const upper = val.trim().toUpperCase().replace(/\s+/g, '_');
  if (upper === 'PLANNED' || upper === 'IN_DEVELOPMENT' || upper === 'IMPLEMENTED' || upper === 'TESTING' || upper === 'VERIFIED') {
    return upper;
  }
  return null;
}

export function normalizeRuntimeStatus(val?: string | null): AgentRuntimeBadgeStatus | null {
  if (!val) return null;
  const upper = val.trim().toUpperCase().replace(/\s+/g, '_');
  if (
    upper === 'ENABLED' ||
    upper === 'DISABLED' ||
    upper === 'RUNNING' ||
    upper === 'IDLE' ||
    upper === 'FAILED' ||
    upper === 'UNAVAILABLE' ||
    upper === 'UNKNOWN'
  ) {
    return upper;
  }
  return null;
}

export function organizationOf(a: AgentSummary): AgentOrganization {
  if (a.organization) return a.organization;
  if (a.category === 'testing') return 'qa';
  if (a.category === 'security') return 'security';
  return 'devops';
}

export function developmentStatus(a: AgentSummary): AgentDevelopmentStatus {
  const norm = normalizeDevStatus(a.developmentStatus);
  if (norm) return norm;
  if (a.built === false) return 'PLANNED';
  return a.usesAi ? 'IMPLEMENTED' : 'VERIFIED';
}

export function runtimeStatus(a: AgentSummary): AgentRuntimeBadgeStatus {
  const norm = normalizeRuntimeStatus(a.runtimeStatus);
  if (norm) return norm;
  if (a.built === false) return 'UNAVAILABLE';
  if (a.state === 'running') return 'RUNNING';
  if (a.state === 'unhealthy') return 'FAILED';
  if (a.state === 'disabled') {
    return a.lastEvent === 'Needs an AI key' ? 'UNAVAILABLE' : 'DISABLED';
  }
  return 'ENABLED';
}

export function availability(a: AgentSummary): Availability {
  if (a.built === false) return 'planned';
  if (a.state === 'disabled') return 'disabled';
  return 'available';
}

/** Enabled or not. Planned agents have no such state. */
export function enabled(a: AgentSummary): boolean | null {
  return availability(a) === 'planned' ? null : a.state !== 'disabled';
}

export interface Filters {
  query: string;
  category: AgentCategory | 'all';
  status: Availability | 'all';
  organization?: AgentOrganization | 'all';
  developmentStatus?: AgentDevelopmentStatus | 'all';
  runtimeStatus?: AgentRuntimeBadgeStatus | 'all';
}

export const NO_FILTERS: Filters = {
  query: '',
  category: 'all',
  status: 'all',
  organization: 'all',
  developmentStatus: 'all',
  runtimeStatus: 'all',
};

export const isFiltered = (f: Filters) =>
  f.query.trim() !== '' ||
  f.category !== 'all' ||
  f.status !== 'all' ||
  (f.organization != null && f.organization !== 'all') ||
  (f.developmentStatus != null && f.developmentStatus !== 'all') ||
  (f.runtimeStatus != null && f.runtimeStatus !== 'all');

/** Filter by name, summary or rule text, category, organization, and status. Available first, then by name. */
export function filterAgents(items: readonly AgentSummary[], f: Filters): AgentSummary[] {
  const q = f.query.trim().toLowerCase();
  const org = f.organization ?? 'all';
  const dev = f.developmentStatus ?? 'all';
  const rt = f.runtimeStatus ?? 'all';
  return items
    .filter((a) => f.category === 'all' || a.category === f.category)
    .filter((a) => org === 'all' || organizationOf(a) === org)
    .filter((a) => f.status === 'all' || availability(a) === f.status)
    .filter((a) => dev === 'all' || developmentStatus(a) === dev)
    .filter((a) => rt === 'all' || runtimeStatus(a) === rt)
    .filter((a) => !q || [a.name, a.summary, a.rule, a.inspiredBy, ORGANIZATION_LABELS[organizationOf(a)]].some((t) => t?.toLowerCase().includes(q)))
    .sort((a, b) => ORDER[availability(a)] - ORDER[availability(b)] || a.name.localeCompare(b.name));
}

export function countByAvailability(items: readonly AgentSummary[]): Record<Availability | 'all', number> {
  const out = { all: items.length, available: 0, disabled: 0, planned: 0 };
  for (const a of items) out[availability(a)] += 1;
  return out;
}

/** Categories that actually appear, in a stable order. */
export function categoriesIn(items: readonly AgentSummary[]): AgentCategory[] {
  const present = new Set(items.map((a) => a.category));
  return (Object.keys(CATEGORY_LABELS) as AgentCategory[]).filter((c) => present.has(c));
}

/**
 * Whether an agent works on `platform`. Platform ids come from the backend (GET /agents);
 * an agent that names none (an older backend) is treated as working on all of `allPlatforms`.
 */
export function onPlatform(a: AgentSummary, platform: string, allPlatforms: readonly string[]): boolean {
  const own = a.platforms?.length ? a.platforms : allPlatforms;
  return own.includes(platform);
}

/** Works on every known platform, so it is listed under each. */
export function isShared(a: AgentSummary, allPlatforms: readonly string[]): boolean {
  return allPlatforms.length > 1 && allPlatforms.every((p) => onPlatform(a, p, allPlatforms));
}
