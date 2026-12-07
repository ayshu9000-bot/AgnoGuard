import { Progress, Statistic } from 'antd';
import { Users, CheckCircle2, PlayCircle, AlertTriangle } from 'lucide-react';
import type { CommandCenterSummary } from '@/types/command-center';
import { Card } from '@/components/ui/card';

interface SummaryCardsProps {
  summary: CommandCenterSummary;
}

export function SummaryCards({ summary }: SummaryCardsProps) {
  const readyPct = Math.round((summary.enabled_agents / (summary.total_agents || 1)) * 100);

  const cards = [
    {
      label: 'Total Agents',
      value: summary.total_agents,
      description: `${summary.total_organizations} organizations`,
      icon: Users,
      color: 'text-primary',
      bg: 'bg-primary/10',
    },
    {
      label: 'Enabled Agents',
      value: summary.enabled_agents,
      description: `${readyPct}% ready`,
      progress: readyPct,
      icon: CheckCircle2,
      color: 'text-success',
      bg: 'bg-success/10',
    },
    {
      label: 'Currently Running',
      value: summary.running_agents,
      description: summary.running_agents > 0 ? 'Running' : 'Idle',
      icon: PlayCircle,
      color: summary.running_agents > 0 ? 'text-info' : 'text-muted-foreground',
      bg: summary.running_agents > 0 ? 'bg-info/10' : 'bg-muted',
    },
    {
      label: 'Requires Attention',
      value: summary.agents_requiring_attention,
      description: summary.agents_requiring_attention > 0 ? 'Failed or unconfigured' : 'Healthy',
      icon: AlertTriangle,
      color: summary.agents_requiring_attention > 0 ? 'text-danger' : 'text-muted-foreground',
      bg: summary.agents_requiring_attention > 0 ? 'bg-danger/10' : 'bg-muted',
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {cards.map((c) => {
        const Icon = c.icon;
        return (
          <Card key={c.label} className="p-4 transition-colors hover:border-border/80">
            <div className="flex items-start justify-between gap-2">
              <Statistic
                title={<span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">{c.label}</span>}
                value={c.value}
                valueStyle={{ fontSize: '1.5rem', fontWeight: 700, lineHeight: 1.2 }}
              />
              <div className={`flex size-8 shrink-0 items-center justify-center rounded-md ${c.bg}`}>
                <Icon className={`size-4 ${c.color}`} />
              </div>
            </div>
            {c.progress !== undefined && (
              <Progress percent={c.progress} size="small" showInfo={false} className="mt-2 mb-0" />
            )}
            <p className="mt-1.5 text-xs text-muted-foreground">{c.description}</p>
          </Card>
        );
      })}
    </div>
  );
}
