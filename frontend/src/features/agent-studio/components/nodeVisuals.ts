import { Bot, FileCheck, GitBranch, Scale, Server, UserCheck, Wrench, type LucideIcon } from 'lucide-react';
import type { NodeKind } from '../workflow/types';

export const KIND_VISUALS: Record<NodeKind, { icon: LucideIcon; iconClass: string; stripeClass: string }> = {
  agent: { icon: Bot, iconClass: 'bg-primary/10 text-primary', stripeClass: 'bg-primary' },
  tool: { icon: Wrench, iconClass: 'bg-info/10 text-info', stripeClass: 'bg-info' },
  mcp: { icon: Server, iconClass: 'bg-accent/10 text-accent', stripeClass: 'bg-accent' },
  condition: { icon: GitBranch, iconClass: 'bg-warning/10 text-warning', stripeClass: 'bg-warning' },
  approval: { icon: UserCheck, iconClass: 'bg-warning/10 text-warning', stripeClass: 'bg-warning' },
  evidence: { icon: FileCheck, iconClass: 'bg-accent/10 text-accent', stripeClass: 'bg-accent' },
  policy: { icon: Scale, iconClass: 'bg-primary/10 text-primary', stripeClass: 'bg-primary' },
};

/** Minimap colours (raw CSS so they work inside the SVG minimap). */
export const KIND_MINIMAP_COLOR: Record<NodeKind, string> = {
  agent: 'hsl(var(--primary))',
  tool: 'hsl(var(--info))',
  mcp: 'hsl(var(--accent))',
  condition: 'hsl(var(--warning))',
  approval: 'hsl(var(--warning))',
  evidence: 'hsl(var(--accent))',
  policy: 'hsl(var(--primary))',
};
