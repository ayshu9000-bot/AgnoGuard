import { Github, FileArchive, Loader2 } from 'lucide-react';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import type { Capability, Product } from '@/types/domain';

export function ProductStatusBadge({ product }: { product: Product }) {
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
  'needs-target': { label: 'Needs target', tone: 'warning' },
  'needs-spec': { label: 'No spec', tone: 'warning' },
  unavailable: { label: 'N/A', tone: 'neutral' },
  blocked: { label: 'Blocked', tone: 'danger' },
};

export function CapabilityBadge({ status }: { status: Capability['status'] }) {
  const meta = CAP_META[status];
  return <Badge tone={meta.tone}>{meta.label}</Badge>;
}

const ASSESSMENT_META: Record<NonNullable<Product['assessment']>['status'], { label: string; tone: BadgeTone }> = {
  preparing: { label: 'Preparing', tone: 'info' },
  running: { label: 'Running', tone: 'primary' },
  'needs-action': { label: 'Needs you', tone: 'warning' },
  complete: { label: 'Done', tone: 'success' },
};

/** Where the latest assessment is: preparing, running, waiting for the user, or done. */
export function AssessmentStatusBadge({ product }: { product: Product }) {
  const a = product.assessment;
  if (!a) return <span className="text-xs text-muted-foreground">—</span>;
  const meta = ASSESSMENT_META[a.status];
  return (
    <Badge tone={meta.tone} title={a.next.message}>
      {a.status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
      {meta.label}
    </Badge>
  );
}

export function SourceIcon({ type }: { type: Product['sourceType'] }) {
  const Icon = type === 'github' ? Github : FileArchive;
  return <Icon className="h-4 w-4 text-muted-foreground" aria-label={type === 'github' ? 'GitHub' : 'ZIP upload'} />;
}

export const ENVIRONMENT_LABELS = { development: 'Development', staging: 'Staging', production: 'Production' } as const;
