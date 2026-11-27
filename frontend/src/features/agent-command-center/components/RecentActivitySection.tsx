import { Link } from 'react-router-dom';
import { Activity, Clock, ExternalLink, Play, Check, X, Wrench, Settings2, GitFork } from 'lucide-react';
import type { RecentAgentActivityItem } from '@/types/command-center';
import { Card, CardHeader, CardBody } from '@/components/ui/card';
import { Badge, type BadgeTone } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface RecentActivitySectionProps {
  activity: RecentAgentActivityItem[];
}

export function RecentActivitySection({ activity }: RecentActivitySectionProps) {
  const getEventIcon = (type: string) => {
    switch (type) {
      case 'agent_started':
        return <Play className="size-3.5 text-info" />;
      case 'agent_completed':
        return <Check className="size-3.5 text-success" />;
      case 'agent_failed':
        return <X className="size-3.5 text-danger" />;
      case 'tool_started':
      case 'tool_completed':
      case 'tool_failed':
        return <Wrench className="size-3.5 text-warning" />;
      case 'config_updated':
        return <Settings2 className="size-3.5 text-primary" />;
      case 'handoff':
        return <GitFork className="size-3.5 text-accent" />;
      default:
        return <Activity className="size-3.5 text-muted-foreground" />;
    }
  };

  const getStatusTone = (status: RecentAgentActivityItem['status']): BadgeTone => {
    switch (status) {
      case 'completed':
        return 'success';
      case 'running':
        return 'info';
      case 'failed':
        return 'danger';
      case 'warning':
        return 'warning';
      case 'info':
      default:
        return 'neutral';
    }
  };

  const formatTimestamp = (iso: string) => {
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) + ' ' + d.toLocaleDateString([], { month: 'short', day: 'numeric' });
    } catch {
      return iso;
    }
  };

  return (
    <Card>
      <CardHeader
        title="Recent Activity"
        actions={
          <div className="flex items-center gap-2">
            <Badge tone="neutral">{activity.length} recorded events</Badge>
            <Link
              to="/agent-studio?mode=runs"
              className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }), 'h-7 px-2 text-xs')}
            >
              <span>View all runs</span>
              <ExternalLink className="size-3 ml-1" />
            </Link>
          </div>
        }
      />
      <CardBody className="p-0">
        {activity.length === 0 ? (
          <div className="flex flex-col items-center justify-center p-8 text-center">
            <Activity className="size-8 text-muted-foreground/40 mb-2" />
            <p className="text-sm font-medium text-foreground">No recent activity recorded</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              Activity events will stream here once agents execute assessments or checks.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-border/60 max-h-[380px] overflow-y-auto">
            {activity.map((item) => (
              <div key={item.id} className="flex items-center justify-between gap-4 p-3 hover:bg-muted/30 transition-colors">
                <div className="flex items-start gap-3 min-w-0">
                  <div className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded border bg-muted/30">
                    {getEventIcon(item.event_type)}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-foreground truncate">{item.agent_name}</span>
                      <span className="text-[10px] text-muted-foreground">·</span>
                      <span className="text-[11px] text-muted-foreground truncate">{item.organization}</span>
                      <Badge tone={getStatusTone(item.status)} className="scale-90 origin-left">
                        {item.status}
                      </Badge>
                    </div>
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-3">
                  <div className="flex items-center gap-1 text-[11px] text-muted-foreground whitespace-nowrap">
                    <Clock className="size-3" />
                    <span>{formatTimestamp(item.timestamp)}</span>
                  </div>
                  {item.link_url && (
                    <Link
                      to={item.link_url}
                      className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }), 'h-7 px-2 text-xs')}
                    >
                      <span>Details</span>
                      <ExternalLink className="size-3 ml-1" />
                    </Link>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </CardBody>
    </Card>
  );
}
