import { Link } from 'react-router-dom';
import { Bot, Shield, Code, ArrowUpRight, CheckCircle2 } from 'lucide-react';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface AddAgentModalProps {
  open: boolean;
  onClose: () => void;
}

export function AddAgentModal({ open, onClose }: AddAgentModalProps) {
  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent
        title="Add AI Engineering Agent"
        description="Register a new specialized agent within AgnoGuard's governed AI workforce"
        className="max-w-xl"
      >
        <div className="space-y-4 text-xs">
          <div className="rounded-lg border bg-muted/30 p-3.5 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground">
              <Shield className="size-4 text-primary" />
              <span>Agent Governance Contract</span>
            </div>
            <p className="text-muted-foreground leading-relaxed">
              In accordance with AgnoGuard's deterministic safety model, agents are registered through typed Python classes inheriting from <code className="bg-muted px-1 py-0.5 rounded text-[11px] font-mono">AgentBase</code>. Every agent must specify:
            </p>
            <ul className="list-disc pl-4 space-y-1 text-muted-foreground">
              <li><strong>Unique Identity & Organization</strong> (QA, Security, or DevOps)</li>
              <li><strong>Input & Output Pydantic Schemas</strong> (strictly typed execution contract)</li>
              <li><strong>Permitted Tools</strong> (enforced via <code className="bg-muted px-1 py-0.5 rounded text-[11px] font-mono">ToolPermissionRegistry</code>)</li>
              <li><strong>Safety Rules</strong> (fail-closed, cannot set release verdicts)</li>
            </ul>
          </div>

          <div className="space-y-2">
            <span className="font-semibold text-foreground">Registration Options:</span>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="rounded-lg border p-3 bg-card hover:border-border/80 transition-all">
                <div className="flex items-center gap-2 font-medium text-foreground mb-1">
                  <Code className="size-4 text-info" />
                  <span>Code Registration</span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  Add an agent file in <code className="text-[10px]">backend/app/agent_platform/agents/</code> and call <code className="text-[10px]">AgentRegistry.register()</code>.
                </p>
              </div>
              <div className="rounded-lg border p-3 bg-card hover:border-border/80 transition-all">
                <div className="flex items-center gap-2 font-medium text-foreground mb-1">
                  <Bot className="size-4 text-success" />
                  <span>Agent Studio Visualizer</span>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  Inspect registered agents, edit per-agent runtime models, parameters, and tokens in Agent Studio.
                </p>
              </div>
            </div>
          </div>

          <div className="rounded-md border border-info/30 bg-info/10 p-2.5 flex items-start gap-2 text-info">
            <CheckCircle2 className="size-4 shrink-0 mt-0.5" />
            <span className="text-[11px]">
              AgnoGuard includes 15 built-in and planned agent definitions across testing, security, operations, and monitoring.
            </span>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t">
            <Button variant="ghost" size="sm" onClick={onClose}>
              Close
            </Button>
            <Link
              to="/agent-studio?mode=create"
              onClick={onClose}
              className={cn(buttonVariants({ size: 'sm' }))}
            >
              <span>Create Agent</span>
              <ArrowUpRight className="size-3.5 ml-1" />
            </Link>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
