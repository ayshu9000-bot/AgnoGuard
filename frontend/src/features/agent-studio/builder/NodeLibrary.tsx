import { useState, type DragEvent, type KeyboardEvent } from 'react';
import { useReactFlow } from '@xyflow/react';
import { Search } from 'lucide-react';
import { Input } from '@/components/ui/form';
import { cn } from '@/lib/utils';
import { KIND_VISUALS } from '../components/nodeVisuals';
import { NODE_TEMPLATES, TEMPLATE_CATEGORIES, type NodeTemplate } from '../workflow/catalog';
import { useBuilderStore } from './store';

export const NODE_DRAG_MIME = 'application/x-agnoguard-node';
const NODE_HALF = { x: 116, y: 36 };

export function NodeLibrary({ className }: { className?: string }) {
  const [query, setQuery] = useState('');
  const addNode = useBuilderStore((s) => s.addNode);
  const { screenToFlowPosition } = useReactFlow();

  const q = query.trim().toLowerCase();
  const matches = (t: NodeTemplate) => !q || t.label.toLowerCase().includes(q) || t.summary.toLowerCase().includes(q);

  const addAtCenter = (templateId: string) => {
    const canvas = document.querySelector<HTMLElement>('[data-workflow-canvas]');
    const rect = canvas?.getBoundingClientRect();
    const center = rect
      ? screenToFlowPosition({ x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 })
      : { x: 0, y: 0 };
    const jitter = () => Math.round(Math.random() * 40 - 20);
    addNode(templateId, { x: center.x - NODE_HALF.x + jitter(), y: center.y - NODE_HALF.y + jitter() });
  };

  return (
    <aside aria-label="Component library" className={cn('flex w-64 shrink-0 flex-col border-r bg-card', className)}>
      <div className="border-b p-3">
        <h2 className="text-sm font-semibold">Components</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Drag onto the canvas, or select and press Enter.</p>
        <div className="relative mt-3">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search components"
            aria-label="Search components"
            className="h-8 pl-8 text-xs"
          />
        </div>
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto p-3">
        {TEMPLATE_CATEGORIES.map((category) => {
          const items = NODE_TEMPLATES.filter((t) => t.category === category && matches(t));
          if (items.length === 0) return null;
          return (
            <section key={category}>
              <h3 className="mb-1.5 px-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{category}</h3>
              <ul className="space-y-1">
                {items.map((template) => (
                  <li key={template.templateId}>
                    <LibraryItem template={template} onAdd={() => addAtCenter(template.templateId)} />
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
        {NODE_TEMPLATES.every((t) => !matches(t)) && (
          <p className="px-1 text-xs text-muted-foreground">No components match “{query}”.</p>
        )}
      </div>
    </aside>
  );
}

function LibraryItem({ template, onAdd }: { template: NodeTemplate; onAdd: () => void }) {
  const visual = KIND_VISUALS[template.kind];
  const Icon = visual.icon;

  const onDragStart = (event: DragEvent<HTMLDivElement>) => {
    event.dataTransfer.setData(NODE_DRAG_MIME, template.templateId);
    event.dataTransfer.effectAllowed = 'move';
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onAdd();
    }
  };

  return (
    <div
      role="button"
      tabIndex={0}
      draggable
      onDragStart={onDragStart}
      onDoubleClick={onAdd}
      onKeyDown={onKeyDown}
      aria-label={`Add ${template.label}`}
      title={template.summary}
      className="group flex cursor-grab items-start gap-2.5 rounded-md border border-transparent px-2 py-1.5 hover:border-border hover:bg-muted/50 focus-visible:border-ring focus-visible:outline-none active:cursor-grabbing"
    >
      <span className={cn('mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md', visual.iconClass)}>
        <Icon className="h-3.5 w-3.5" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium">{template.label}</span>
        <span className="line-clamp-2 block text-xs text-muted-foreground">{template.summary}</span>
      </span>
    </div>
  );
}
