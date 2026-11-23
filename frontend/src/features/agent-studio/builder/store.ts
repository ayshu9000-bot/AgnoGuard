import { create } from 'zustand';
import {
  applyEdgeChanges,
  applyNodeChanges,
  type Connection,
  type EdgeChange,
  type NodeChange,
  type NodeRemoveChange,
  type XYPosition,
} from '@xyflow/react';
import { describeError } from '@/api/errors';
import { createId } from '@/lib/id';
import { getTemplate } from '../workflow/catalog';
import { createExampleWorkflow } from '../workflow/example';
import {
  loadHistory,
  loadLocalDraft,
  saveWorkflow as persistWorkflow,
  type HistoryEntry,
  type SaveTarget,
} from '../workflow/persistence';
import { WORKFLOW_TEMPLATES } from '../workflow/templates';
import { checkConnection } from '../workflow/rules';
import { fromDefinition, toDefinition } from '../workflow/serialize';
import type { AgnoEdge, AgnoNode, AgnoNodeData, NodeConfig, WorkflowDefinition } from '../workflow/types';
import { validateWorkflow } from '../workflow/validation';

/*
 * Builder state is strictly the *draft definition* being edited in the browser.
 * It never contains execution state — that comes from the backend event stream
 * in Live Execution mode.
 */

export type SaveStatus = 'unsaved' | 'saved' | 'dirty' | 'saving' | 'error' | 'invalid';

export interface SaveState {
  status: SaveStatus;
  target: SaveTarget | null;
  savedAt: string | null;
  message: string | null;
}

export interface CanvasNotice {
  tone: 'warning' | 'info';
  message: string;
}

interface BuilderState {
  workflowId: string;
  name: string;
  version: string;
  nodes: AgnoNode[];
  edges: AgnoEdge[];
  selectedNodeId: string | null;
  issuesOpen: boolean;
  notice: CanvasNotice | null;
  save: SaveState;
  revision: number;
  /** Saved versions recorded in this browser, newest first. */
  history: HistoryEntry[];

  onNodesChange: (changes: NodeChange<AgnoNode>[]) => void;
  onEdgesChange: (changes: EdgeChange<AgnoEdge>[]) => void;
  connect: (connection: Connection) => void;
  addNode: (templateId: string, position: XYPosition) => void;
  duplicateNode: (id: string) => void;
  removeNode: (id: string) => void;
  selectNode: (id: string | null) => void;
  updateNodeMeta: (id: string, patch: { label?: string; description?: string }) => void;
  updateConfig: (id: string, config: NodeConfig) => void;
  setName: (name: string) => void;
  setVersion: (version: string) => void;
  setIssuesOpen: (open: boolean) => void;
  dismissNotice: () => void;
  loadTemplate: (templateId: string) => void;
  restoreVersion: (entryId: string) => void;
  saveWorkflow: () => Promise<void>;
}

const draft = loadLocalDraft();
const initialDefinition = draft ?? createExampleWorkflow();
const initialGraph = fromDefinition(initialDefinition);

const STRUCTURAL_CHANGES = new Set(['position', 'remove', 'add', 'replace']);

export const useBuilderStore = create<BuilderState>()((set, get) => {
  const markDirty = () =>
    set((s) => ({
      revision: s.revision + 1,
      save: s.save.status === 'saving' ? s.save : { ...s.save, status: 'dirty', message: null },
    }));

  const mapNode = (id: string, fn: (data: AgnoNodeData) => AgnoNodeData) =>
    set((s) => ({ nodes: s.nodes.map((n) => (n.id === id ? { ...n, data: fn(n.data) } : n)) }));

  /** Replace the canvas with a definition. Leaves the result unsaved. */
  const loadDefinition = (definition: WorkflowDefinition, message: string) => {
    set({
      workflowId: definition.id,
      name: definition.name,
      version: definition.version,
      ...fromDefinition(structuredClone(definition)),
      selectedNodeId: null,
      notice: { tone: 'info', message },
    });
    markDirty();
  };

  return {
    workflowId: initialDefinition.id,
    name: initialDefinition.name,
    version: initialDefinition.version,
    nodes: initialGraph.nodes,
    edges: initialGraph.edges,
    selectedNodeId: null,
    issuesOpen: false,
    notice: draft ? { tone: 'info', message: 'Restored your draft from this browser.' } : null,
    save: draft
      ? { status: 'saved', target: 'local', savedAt: draft.updatedAt, message: null }
      : { status: 'unsaved', target: null, savedAt: null, message: null },
    revision: 0,
    history: loadHistory(),

    onNodesChange: (changes) => {
      const removed = new Set(changes.filter((c): c is NodeRemoveChange => c.type === 'remove').map((c) => c.id));
      set((s) => ({
        nodes: applyNodeChanges(changes, s.nodes),
        selectedNodeId: s.selectedNodeId && removed.has(s.selectedNodeId) ? null : s.selectedNodeId,
      }));
      if (changes.some((c) => STRUCTURAL_CHANGES.has(c.type))) markDirty();
    },

    onEdgesChange: (changes) => {
      set((s) => ({ edges: applyEdgeChanges(changes, s.edges) }));
      if (changes.some((c) => STRUCTURAL_CHANGES.has(c.type))) markDirty();
    },

    connect: (connection) => {
      const { nodes, edges } = get();
      const source = nodes.find((n) => n.id === connection.source);
      const target = nodes.find((n) => n.id === connection.target);
      if (!source || !target) return;
      const result = checkConnection(source, target, edges);
      if (!result.ok) {
        set({ notice: { tone: 'warning', message: result.reason } });
        return;
      }
      set((s) => ({ edges: [...s.edges, { id: createId('e'), source: source.id, target: target.id }], notice: null }));
      markDirty();
    },

    addNode: (templateId, position) => {
      const template = getTemplate(templateId);
      if (!template) return;
      const node: AgnoNode = { id: createId(template.kind), type: 'agno', position, data: template.create(), selected: true };
      set((s) => ({
        nodes: [...s.nodes.map((n) => (n.selected ? { ...n, selected: false } : n)), node],
        selectedNodeId: node.id,
        notice: null,
      }));
      markDirty();
    },

    duplicateNode: (id) => {
      const source = get().nodes.find((n) => n.id === id);
      if (!source) return;
      const copy: AgnoNode = {
        id: createId(source.data.kind),
        type: 'agno',
        position: { x: source.position.x + 40, y: source.position.y + 80 },
        data: { ...structuredClone(source.data), label: `${source.data.label} (copy)` },
        selected: true,
      };
      set((s) => ({
        nodes: [...s.nodes.map((n) => (n.selected ? { ...n, selected: false } : n)), copy],
        selectedNodeId: copy.id,
      }));
      markDirty();
    },

    removeNode: (id) => {
      set((s) => ({
        nodes: s.nodes.filter((n) => n.id !== id),
        edges: s.edges.filter((e) => e.source !== id && e.target !== id),
        selectedNodeId: s.selectedNodeId === id ? null : s.selectedNodeId,
      }));
      markDirty();
    },

    selectNode: (selectedNodeId) => set({ selectedNodeId }),

    updateNodeMeta: (id, patch) => {
      mapNode(id, (data) => ({ ...data, ...patch }) as AgnoNodeData);
      markDirty();
    },

    updateConfig: (id, config) => {
      mapNode(id, (data) => ({ ...data, config }) as AgnoNodeData);
      markDirty();
    },

    setName: (name) => {
      set({ name });
      markDirty();
    },

    setVersion: (version) => {
      set({ version });
      markDirty();
    },

    setIssuesOpen: (issuesOpen) => set({ issuesOpen }),
    dismissNotice: () => set({ notice: null }),

    loadTemplate: (templateId) => {
      const template = WORKFLOW_TEMPLATES.find((t) => t.id === templateId);
      if (!template) return;
      loadDefinition(template.create(), `Loaded the “${template.name}” template.`);
    },

    restoreVersion: (entryId) => {
      const entry = get().history.find((h) => h.entryId === entryId);
      if (!entry) return;
      loadDefinition(entry.definition, `Restored v${entry.definition.version}. Save to make it the current version.`);
    },

    saveWorkflow: async () => {
      const state = get();
      if (state.save.status === 'saving') return;

      const issues = validateWorkflow(state);
      const errors = issues.filter((i) => i.severity === 'error').length;
      if (errors > 0) {
        set({
          issuesOpen: true,
          save: { ...state.save, status: 'invalid', message: `Fix ${errors} error${errors === 1 ? '' : 's'} before saving.` },
        });
        return;
      }

      const revisionAtSave = state.revision;
      set({ save: { ...state.save, status: 'saving', message: null } });
      try {
        const result = await persistWorkflow(toDefinition(state));
        set((s) => ({
          history: loadHistory(),
          save: {
            status: s.revision === revisionAtSave ? 'saved' : 'dirty',
            target: result.target,
            savedAt: result.savedAt,
            message: null,
          },
        }));
      } catch (error) {
        set((s) => ({ save: { ...s.save, status: 'error', message: describeError(error).message } }));
      }
    },
  };
});
