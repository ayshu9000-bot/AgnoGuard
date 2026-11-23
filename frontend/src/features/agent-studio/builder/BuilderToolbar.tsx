import { useEffect } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, CircleDot, Loader2, PanelLeft, Save } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tooltip } from '@/components/ui/tooltip';
import { useNow } from '@/lib/hooks';
import { cn, formatRelative } from '@/lib/utils';
import { useWorkflowIssues } from './issues';
import { useBuilderStore, type SaveState } from './store';
import { HistoryButton, TemplatesButton } from './WorkflowVersions';

export function BuilderToolbar({ onToggleLibrary }: { onToggleLibrary: () => void }) {
  const name = useBuilderStore((s) => s.name);
  const version = useBuilderStore((s) => s.version);
  const setName = useBuilderStore((s) => s.setName);
  const setVersion = useBuilderStore((s) => s.setVersion);
  const save = useBuilderStore((s) => s.save);
  const saveWorkflow = useBuilderStore((s) => s.saveWorkflow);
  const issuesOpen = useBuilderStore((s) => s.issuesOpen);
  const setIssuesOpen = useBuilderStore((s) => s.setIssuesOpen);

  const issues = useWorkflowIssues();
  const errors = issues.filter((i) => i.severity === 'error').length;
  const warnings = issues.length - errors;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        void saveWorkflow();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [saveWorkflow]);

  return (
    <div className="flex h-12 shrink-0 items-center gap-2 border-b bg-card px-3">
      <Button variant="ghost" size="icon" className="lg:hidden" onClick={onToggleLibrary} aria-label="Toggle component library">
        <PanelLeft />
      </Button>

      <input
        aria-label="Workflow name"
        value={name}
        maxLength={80}
        onChange={(e) => setName(e.target.value)}
        className="h-8 w-full min-w-0 max-w-[280px] rounded-md border border-transparent bg-transparent px-2 text-sm font-semibold hover:border-input focus:border-ring focus:outline-none focus:ring-2 focus:ring-ring/30"
      />
      <Tooltip content="Semantic version of this workflow definition (major.minor.patch).">
        <label className="flex shrink-0 items-center rounded-md border bg-muted/40 pl-2 text-xs text-muted-foreground focus-within:border-ring">
          v
          <input
            aria-label="Workflow version"
            value={version}
            maxLength={20}
            onChange={(e) => setVersion(e.target.value)}
            className="h-7 w-16 bg-transparent px-1 font-mono text-xs text-foreground focus:outline-none"
          />
        </label>
      </Tooltip>

      <SaveStatusIndicator save={save} />

      <div className="ml-auto flex shrink-0 items-center gap-1.5">
        <Tooltip content={issuesOpen ? 'Hide validation results' : 'Show validation results'}>
          <Button variant="outline" size="sm" onClick={() => setIssuesOpen(!issuesOpen)} aria-pressed={issuesOpen}>
            {errors > 0 ? (
              <AlertCircle className="text-danger" />
            ) : warnings > 0 ? (
              <AlertTriangle className="text-warning" />
            ) : (
              <CheckCircle2 className="text-success" />
            )}
            <span className="hidden sm:inline">Validate</span>
            {issues.length > 0 && <span className="tabular-nums">({issues.length})</span>}
          </Button>
        </Tooltip>
        <TemplatesButton />
        <HistoryButton />
        <Tooltip content="Validate and save (Ctrl+S)">
          <Button size="sm" onClick={() => void saveWorkflow()} disabled={save.status === 'saving'}>
            {save.status === 'saving' ? <Loader2 className="animate-spin" /> : <Save />}
            Save
          </Button>
        </Tooltip>
      </div>
    </div>
  );
}

function SaveStatusIndicator({ save }: { save: SaveState }) {
  const now = useNow(30_000, save.status === 'saved');

  const content = (() => {
    switch (save.status) {
      case 'unsaved':
        return { icon: CircleDot, tone: 'text-muted-foreground', text: 'Not saved yet' };
      case 'dirty':
        return { icon: CircleDot, tone: 'text-warning', text: 'Unsaved changes' };
      case 'saving':
        return { icon: Loader2, tone: 'text-muted-foreground', text: 'Saving…', spin: true };
      case 'saved':
        return {
          icon: CheckCircle2,
          tone: 'text-success',
          text: `${save.target === 'local' ? 'Draft saved in this browser' : 'Saved to AgnoGuard'} · ${formatRelative(save.savedAt, now)}`,
        };
      case 'invalid':
        return { icon: AlertCircle, tone: 'text-danger', text: save.message ?? 'Fix validation errors before saving' };
      case 'error':
        return { icon: AlertCircle, tone: 'text-danger', text: `Save failed: ${save.message ?? 'unknown error'}` };
    }
  })();

  const Icon = content.icon;
  const tip =
    save.target === 'local'
      ? 'No backend is connected. The draft is stored in this browser only and is not visible to the orchestrator.'
      : save.target === 'backend'
        ? 'The definition was accepted by the AgnoGuard backend.'
        : 'Saving validates the workflow first.';

  return (
    <Tooltip content={tip}>
      <span role="status" className={cn('hidden min-w-0 items-center gap-1.5 truncate text-xs md:inline-flex', content.tone)}>
        <Icon className={cn('h-3.5 w-3.5 shrink-0', 'spin' in content && content.spin && 'animate-spin')} aria-hidden />
        <span className="truncate">{content.text}</span>
      </span>
    </Tooltip>
  );
}
