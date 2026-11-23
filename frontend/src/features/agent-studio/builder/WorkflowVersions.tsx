import { useState } from 'react';
import { History, LayoutTemplate } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ConfirmDialog, Dialog, DialogContent } from '@/components/ui/dialog';
import { EmptyState } from '@/components/ui/feedback';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Tooltip } from '@/components/ui/tooltip';
import { formatDateTime, formatRelative } from '@/lib/utils';
import { WORKFLOW_TEMPLATES } from '../workflow/templates';
import { useBuilderStore } from './store';

/** Choose a reusable template. Loading replaces the canvas, so it asks first. */
export function TemplatesButton() {
  const loadTemplate = useBuilderStore((s) => s.loadTemplate);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const pendingTemplate = WORKFLOW_TEMPLATES.find((t) => t.id === pending);

  return (
    <>
      <Tooltip content="Start from a reusable workflow template">
        <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
          <LayoutTemplate />
          <span className="hidden xl:inline">Templates</span>
        </Button>
      </Tooltip>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent title="Workflow templates" description="Each template is a valid, editable definition. Loading one does not run anything.">
          <ul className="space-y-2">
            {WORKFLOW_TEMPLATES.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => setPending(t.id)}
                  className="w-full rounded-md border px-3 py-2.5 text-left hover:border-primary/40 hover:bg-primary/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <div className="text-sm font-medium">{t.name}</div>
                  <div className="mt-0.5 text-xs text-muted-foreground">{t.description}</div>
                </button>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => !o && setPending(null)}
        title={`Load “${pendingTemplate?.name ?? ''}”?`}
        description="The current canvas will be replaced. Saved versions remain available in History."
        confirmLabel="Load template"
        onConfirm={() => {
          if (pending) loadTemplate(pending);
          setOpen(false);
        }}
      />
    </>
  );
}

/** Saved versions of workflows, recorded in this browser. */
export function HistoryButton() {
  const history = useBuilderStore((s) => s.history);
  const restoreVersion = useBuilderStore((s) => s.restoreVersion);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const pendingEntry = history.find((h) => h.entryId === pending);

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <Tooltip content="Version history">
          <PopoverTrigger asChild>
            <Button variant="ghost" size="sm" aria-label="Version history">
              <History />
              <span className="hidden xl:inline">History</span>
            </Button>
          </PopoverTrigger>
        </Tooltip>
        <PopoverContent align="end" className="w-80 p-0">
          <div className="border-b px-3 py-2">
            <div className="text-sm font-semibold">Version history</div>
            <div className="text-xs text-muted-foreground">Saves recorded in this browser, newest first.</div>
          </div>
          {history.length === 0 ? (
            <EmptyState icon={History} title="No saved versions" description="Each time you save, the version is recorded here." className="py-6" />
          ) : (
            <ul className="max-h-72 divide-y overflow-y-auto">
              {history.map((entry) => (
                <li key={entry.entryId} className="flex items-center gap-2 px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 text-sm">
                      <span className="font-mono text-xs">v{entry.definition.version}</span>
                      <span className="truncate font-medium">{entry.definition.name}</span>
                    </div>
                    <div className="text-[11px] text-muted-foreground" title={formatDateTime(entry.savedAt)}>
                      {formatRelative(entry.savedAt)} · {entry.definition.nodes.length} nodes ·{' '}
                      {entry.target === 'backend' ? 'saved to AgnoGuard' : 'local draft'}
                    </div>
                  </div>
                  <Button variant="outline" size="sm" onClick={() => setPending(entry.entryId)}>
                    Restore
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </PopoverContent>
      </Popover>
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => !o && setPending(null)}
        title={`Restore v${pendingEntry?.definition.version ?? ''}?`}
        description="The current canvas will be replaced with this saved version. It stays unsaved until you save it."
        confirmLabel="Restore version"
        onConfirm={() => {
          if (pending) restoreVersion(pending);
          setOpen(false);
        }}
      />
    </>
  );
}
