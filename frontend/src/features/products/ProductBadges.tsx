import { Github, FileArchive, Loader2, Smartphone } from 'lucide-react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import type { Capability, Product } from '@/types/domain';

/** What the owner needs to know: "ready" splits into waiting for the pre-flight confirmation, or confirmed. */
export type ProductState = 'awaiting' | 'building' | 'buildFailed' | 'queued' | 'processing' | 'ready' | 'failed';

export const PRODUCT_STATE_LABELS: Record<ProductState, string> = {
  awaiting: 'Needs confirmation',
  building: 'Building',
  buildFailed: 'Build failed',
  queued: 'Queued',
  processing: 'Processing',
  ready: 'Ready',
  failed: 'Failed',
};

export function productState(product: Product): ProductState {
  if (product.status === 'ready' && product.discovery?.preflight?.confirmed === false) return 'awaiting';
  if (product.status === 'ready' && product.sandbox?.needed) {
    if (product.sandbox.status === 'building' || product.sandbox.status === 'starting') return 'building';
    if (product.sandbox.status === 'failed') return 'buildFailed';
  }
  return product.status;
}

export function ProductStatusBadge({ product }: { product: Product }) {
  const state = productState(product);
  if (state === 'awaiting') return <Badge tone="warning">{PRODUCT_STATE_LABELS.awaiting}</Badge>;
  if (state === 'building') return <Badge tone="info"><Loader2 className="h-3 w-3 animate-spin" aria-hidden />{PRODUCT_STATE_LABELS.building}</Badge>;
  if (state === 'buildFailed') return <Badge tone="danger">{PRODUCT_STATE_LABELS.buildFailed}</Badge>;
  switch (product.status) {
    case 'queued':
      return <Badge tone="neutral">Queued</Badge>;
    case 'processing':
      return (
        <Badge tone="info">
          <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
          {product.statusDetail ?? 'Processing'}
        </Badge>
      );
    case 'ready':
      return <Badge tone="success">Ready</Badge>;
    case 'failed':
      return <Badge tone="danger">Failed</Badge>;
  }
}

const CAP_META: Record<Capability['status'], { label: string; tone: BadgeTone }> = {
  ready: { label: 'Ready', tone: 'success' },
  'needs-build': { label: 'Build first', tone: 'warning' },
  'needs-target': { label: 'Needs target', tone: 'warning' },
  'needs-spec': { label: 'No spec', tone: 'warning' },
  unavailable: { label: 'N/A', tone: 'neutral' },
  blocked: { label: 'Blocked', tone: 'danger' },
};

export function CapabilityBadge({ status }: { status: Capability['status'] }) {
  const meta = CAP_META[status];
  return <Badge tone={meta.tone}>{meta.label}</Badge>;
}

export function SourceIcon({ type }: { type: Product['sourceType'] }) {
  const isMobile = type === 'apk' || type === 'aab' || type === 'ipa';
  const Icon = type === 'github' ? Github : isMobile ? Smartphone : FileArchive;
  const label = type === 'github' ? 'GitHub' : isMobile ? `${type.toUpperCase()} package` : 'ZIP upload';
  return <Icon className="h-4 w-4 text-muted-foreground" aria-label={label} />;
}

export const ENVIRONMENT_LABELS = { development: 'Development', staging: 'Staging', production: 'Production' } as const;
export const RISK_LABELS = { tier_1: 'Tier 1 · High', tier_2: 'Tier 2 · Medium', tier_3: 'Tier 3 · Low' } as const;
