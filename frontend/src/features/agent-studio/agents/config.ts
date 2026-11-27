import type { AgentConfig, AgentProvider } from '@/types/domain';
import type { AgentConfigInput } from '@/api/services';

/**
 * The fields the backend saves and applies when the agent runs (PUT /agents/{id}/config):
 * enabled, provider, model, temperature, max tokens, timeout. The limits below are the backend's own.
 */
export const LIMITS = {
  temperature: { min: 0, max: 2 },
  maxTokens: { min: 256, max: 8192 },
  timeoutS: { min: 10, max: 900 },
  model: { max: 150 },
} as const;

/** Only providers the backend can build (agent_platform/config.py PROVIDERS). */
export const PROVIDERS: { value: AgentProvider; label: string }[] = [
  { value: 'anthropic', label: 'Anthropic' },
  { value: 'openrouter', label: 'OpenRouter' },
  { value: 'ollama', label: 'Ollama Cloud' },
];

/** What the form holds: text for the inputs, so half-typed numbers are not lost. */
export interface Form {
  enabled: boolean;
  provider: AgentProvider | '';
  model: string;
  temperature: string;
  maxTokens: string;
  timeoutS: string;
}

export const DEFAULT_FORM: Form = { enabled: true, provider: '', model: '', temperature: '', maxTokens: '2048', timeoutS: '120' };

export const toForm = (c: AgentConfig): Form => ({
  enabled: c.enabled,
  provider: c.providerOverride ?? '',
  model: c.modelOverride ?? '',
  temperature: c.temperature === null ? '' : String(c.temperature),
  maxTokens: String(c.maxTokens),
  timeoutS: String(c.timeoutS),
});

export type Errors = Partial<Record<'model' | 'temperature' | 'maxTokens' | 'timeoutS', string>>;

const num = (s: string) => (s.trim() === '' ? NaN : Number(s));

export function validate(f: Form): Errors {
  const e: Errors = {};
  if (f.model.trim().length > LIMITS.model.max) e.model = `At most ${LIMITS.model.max} characters`;
  if (f.temperature.trim() !== '') {
    const t = num(f.temperature);
    if (Number.isNaN(t) || t < LIMITS.temperature.min || t > LIMITS.temperature.max) e.temperature = `${LIMITS.temperature.min} to ${LIMITS.temperature.max}`;
  }
  const m = num(f.maxTokens);
  if (!Number.isInteger(m) || m < LIMITS.maxTokens.min || m > LIMITS.maxTokens.max) e.maxTokens = `${LIMITS.maxTokens.min} to ${LIMITS.maxTokens.max}`;
  const t = num(f.timeoutS);
  if (Number.isNaN(t) || t < LIMITS.timeoutS.min || t > LIMITS.timeoutS.max) e.timeoutS = `${LIMITS.timeoutS.min} to ${LIMITS.timeoutS.max} seconds`;
  return e;
}

export const isValid = (f: Form) => Object.keys(validate(f)).length === 0;

/** The request body. `parameters` is sent back as loaded, so saving here never wipes it. */
export const toInput = (f: Form, saved: AgentConfig): AgentConfigInput => ({
  enabled: f.enabled,
  providerOverride: f.provider || null,
  modelOverride: f.model.trim() || null,
  temperature: f.temperature.trim() === '' ? null : Number(f.temperature),
  maxTokens: Number(f.maxTokens),
  timeoutS: Number(f.timeoutS),
  parameters: saved.parameters,
});

/** Unsaved changes: the form differs from what is saved (blank and unset are the same thing). */
export function isDirty(f: Form, saved: AgentConfig): boolean {
  const s = toForm(saved);
  const same = (a: string, b: string) => a.trim() === b.trim();
  return (
    f.enabled !== s.enabled ||
    f.provider !== s.provider ||
    !same(f.model, s.model) ||
    !same(f.temperature, s.temperature) ||
    !same(f.maxTokens, s.maxTokens) ||
    !same(f.timeoutS, s.timeoutS)
  );
}
