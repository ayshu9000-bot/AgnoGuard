import { ApiError } from '@/api/errors';
import type { BadgeTone } from '@/components/ui/badge';
import type { AgentRunStatus } from '@/types/domain';

/** The states the backend gives a run. Nothing leaves a final state. */
export const STATUS: Record<AgentRunStatus, { label: string; tone: BadgeTone; final: boolean }> = {
  queued: { label: 'Queued', tone: 'neutral', final: false },
  running: { label: 'Running', tone: 'info', final: false },
  completed: { label: 'Completed', tone: 'success', final: true },
  failed: { label: 'Failed', tone: 'danger', final: true },
  cancelled: { label: 'Cancelled', tone: 'neutral', final: true },
  timed_out: { label: 'Timed out', tone: 'warning', final: true },
};

export const STATUSES = Object.keys(STATUS) as AgentRunStatus[];
export const isActive = (s: AgentRunStatus) => !STATUS[s].final;

export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
  return `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`;
}

/** The agent's input form is built from its JSON schema (GET /agents/{id} -> input_schema). Flat fields only. */
export interface Field {
  name: string;
  label: string;
  hint?: string;
  kind: 'text' | 'integer' | 'number' | 'boolean' | 'unsupported';
  required: boolean;
  min?: number;
  max?: number;
  default?: unknown;
}

type Prop = { type?: string; anyOf?: Prop[]; title?: string; description?: string; minimum?: number; maximum?: number; default?: unknown };
export type Schema = { properties?: Record<string, Prop>; required?: string[] } | null;

const kindOf = (p: Prop): Field['kind'] => {
  const t = p.type ?? p.anyOf?.find((x) => x.type && x.type !== 'null')?.type;
  return t === 'string' ? 'text' : t === 'integer' ? 'integer' : t === 'number' ? 'number' : t === 'boolean' ? 'boolean' : 'unsupported';
};

export function fieldsOf(schema: Schema): Field[] {
  const required = new Set(schema?.required ?? []);
  return Object.entries(schema?.properties ?? {}).map(([name, p]) => ({
    name,
    label: p.title ?? name,
    hint: p.description,
    kind: kindOf(p),
    required: required.has(name),
    min: p.minimum,
    max: p.maximum,
    default: p.default,
  }));
}

export type Values = Record<string, string | boolean>;

export const initialValues = (fields: Field[]): Values =>
  Object.fromEntries(fields.filter((f) => f.kind !== 'unsupported').map((f) => [f.name, f.kind === 'boolean' ? Boolean(f.default) : f.default === undefined ? '' : String(f.default)]));

/** Checked here for a fast answer; the backend checks again and its answer is the one that counts. */
export function validate(fields: Field[], v: Values): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of fields) {
    const raw = v[f.name];
    if (f.kind === 'boolean' || f.kind === 'unsupported') continue;
    const text = String(raw ?? '').trim();
    if (text === '') {
      if (f.required) errors[f.name] = 'Required';
      continue;
    }
    if (f.kind === 'integer' || f.kind === 'number') {
      const n = Number(text);
      if (Number.isNaN(n) || (f.kind === 'integer' && !Number.isInteger(n))) errors[f.name] = f.kind === 'integer' ? 'A whole number' : 'A number';
      else if (f.min !== undefined && n < f.min) errors[f.name] = `At least ${f.min}`;
      else if (f.max !== undefined && n > f.max) errors[f.name] = `At most ${f.max}`;
    }
  }
  return errors;
}

/** The request's params. Blank optional fields are left out so the agent's own defaults apply. */
export function toParams(fields: Field[], v: Values): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    const raw = v[f.name];
    if (f.kind === 'unsupported') continue;
    if (f.kind === 'boolean') out[f.name] = Boolean(raw);
    else if (String(raw ?? '').trim() !== '') out[f.name] = f.kind === 'text' ? String(raw).trim() : Number(raw);
  }
  return out;
}

/** The backend's own field messages for a refused input: 422 with `detail: [{ field, message }]`. */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.status !== 422) return {};
  const body = error.detail as { detail?: unknown } | undefined;
  if (!Array.isArray(body?.detail)) return {};
  const out: Record<string, string> = {};
  for (const item of body.detail as { field?: unknown; message?: unknown }[]) {
    if (typeof item?.field === 'string' && typeof item.message === 'string') out[item.field] = item.message;
  }
  return out;
}

/** One key per attempt. The same key sent twice is the same run on the server, so a double click can't start two. */
export const newKey = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`);

export interface AgentChoice {
  id: string;
  name: string;
  executable: boolean;
  why: string | null;
}

/** Which agents can be picked: available ones. Planned, disabled and check-only ones are listed but not selectable. */
export function choices(agents: { id: string; name: string; built?: boolean; state: string; lastEvent: string | null; runnable?: boolean }[]): AgentChoice[] {
  return agents
    .map((a) => {
      const planned = a.built === false;
      const disabled = !planned && a.state === 'disabled';
      const embedded = !planned && !disabled && a.runnable === false; // its work runs inside checks; there is no standalone run
      return {
        id: a.id,
        name: a.name,
        executable: !planned && !disabled && !embedded,
        why: planned ? 'Planned' : disabled ? (a.lastEvent ?? 'Disabled') : embedded ? 'Runs inside checks' : null,
      };
    })
    .sort((a, b) => Number(b.executable) - Number(a.executable) || a.name.localeCompare(b.name));
}
