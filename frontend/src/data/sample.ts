/**
 * ─────────────────────────────────────────────────────────────────────────────
 *  DEVELOPMENT SAMPLE DATA — NOT OPERATIONAL DATA
 * ─────────────────────────────────────────────────────────────────────────────
 * Used only when VITE_ENABLE_SAMPLE_DATA=true in a development build AND no
 * backend is configured (see src/api/services.ts). Every record is prefixed
 * "Sample" / "SMP-" and the UI shows a "Development sample data" label wherever
 * it is rendered, so it can never be mistaken for real results.
 */
import type { CurrentUser, Product } from '@/types/domain';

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


export const SAMPLE_USER: CurrentUser = {
  id: 'sample-user',
  displayName: 'Sample User',
  email: null,
  organizationName: 'Sample workspace',
  roles: ['viewer'],
};
