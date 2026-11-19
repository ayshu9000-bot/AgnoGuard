import { apiRequest } from '@/api/client';
import { endpoints } from '@/api/endpoints';
import { env } from '@/config/env';
import { parseWorkflowDefinition } from './schema';
import type { WorkflowDefinition } from './types';

const LOCAL_DRAFT_KEY = 'agnoguard.workflow.draft.v1';
const HISTORY_KEY = 'agnoguard.workflow.history.v1';
const MAX_HISTORY = 25;

export type SaveTarget = 'backend' | 'local';

export interface SaveResult {
  target: SaveTarget;
  savedAt: string;
}

export interface HistoryEntry {
  entryId: string;
  savedAt: string;
  target: SaveTarget;
  definition: WorkflowDefinition;
}

/**
 * Saves a validated definition. With a backend it is sent to the (proposed)
 * PUT /workflows/{id} endpoint, where the backend must re-validate it. Without a
 * backend it is kept as a browser-local draft and the UI says so explicitly.
 * Every successful save is also recorded in this browser's version history.
 */
export async function saveWorkflow(definition: WorkflowDefinition): Promise<SaveResult> {
  let result: SaveResult;
  if (env.apiBaseUrl) {
    const saved = await apiRequest<{ id: string; version: string; updatedAt: string }>(endpoints.workflow(definition.id), {
      method: 'PUT',
      body: definition,
    });
    result = { target: 'backend', savedAt: saved.updatedAt ?? definition.updatedAt };
  } else {
    window.localStorage.setItem(LOCAL_DRAFT_KEY, JSON.stringify(definition));
    result = { target: 'local', savedAt: definition.updatedAt };
  }
  appendHistory({ entryId: `${definition.id}@${result.savedAt}`, savedAt: result.savedAt, target: result.target, definition });
  return result;
}

/** Loads the browser-local draft, if any. Invalid or tampered drafts are ignored. */
export function loadLocalDraft(): WorkflowDefinition | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.localStorage.getItem(LOCAL_DRAFT_KEY);
    if (!raw) return null;
    const parsed = parseWorkflowDefinition(JSON.parse(raw));
    if (!parsed.ok) {
      console.warn('Ignoring invalid local workflow draft:', parsed.error);
      return null;
    }
    return parsed.definition;
  } catch {
    return null;
  }
}

/** Version history kept in this browser, newest first. Entries failing the schema are dropped. */
export function loadHistory(): HistoryEntry[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    const list: unknown = JSON.parse(raw);
    if (!Array.isArray(list)) return [];
    return list.flatMap((item): HistoryEntry[] => {
      if (!item || typeof item !== 'object') return [];
      const entry = item as Partial<HistoryEntry>;
      const parsed = parseWorkflowDefinition(entry.definition);
      if (!parsed.ok || typeof entry.entryId !== 'string' || typeof entry.savedAt !== 'string') return [];
      return [{ entryId: entry.entryId, savedAt: entry.savedAt, target: entry.target === 'backend' ? 'backend' : 'local', definition: parsed.definition }];
    });
  } catch {
    return [];
  }
}

function appendHistory(entry: HistoryEntry) {
  try {
    const next = [entry, ...loadHistory()].slice(0, MAX_HISTORY);
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(next));
  } catch {
    /* history is a convenience; failing to record it must not fail the save */
  }
}
