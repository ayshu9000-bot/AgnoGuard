import { describe, expect, it } from 'vitest';
import type { AgentConfig } from '@/types/domain';
import { fromWire, toWire } from '@/api/services';
import { DEFAULT_FORM, isDirty, isValid, toForm, toInput, validate } from './config';

// Shaped like the real GET /agents/{id}/config response.
const wire = {
  agent_id: 'testing-agent', product_id: null, saved: true, enabled: true, provider_override: 'anthropic' as const, model_override: 'claude-x',
  temperature: 0.4, max_tokens: 1024, timeout_s: 60, parameters: { keep: 'me' }, updated_at: '2026-11-24T10:00:00+00:00',
};
const saved = (over: Partial<AgentConfig> = {}): AgentConfig => ({ ...fromWire(wire), ...over });

describe('agent configuration form', () => {
  it('maps the backend (snake_case) response to the app shape and back', () => {
    const c = fromWire(wire);
    expect(c).toMatchObject({ agentId: 'testing-agent', providerOverride: 'anthropic', modelOverride: 'claude-x', temperature: 0.4, maxTokens: 1024, timeoutS: 60 });
    expect(toWire(c)).toEqual({ enabled: true, provider_override: 'anthropic', model_override: 'claude-x', temperature: 0.4, max_tokens: 1024, timeout_s: 60, parameters: { keep: 'me' } });
  });

  it('shows saved values in the form and the defaults when nothing is saved', () => {
    expect(toForm(saved())).toEqual({ enabled: true, provider: 'anthropic', model: 'claude-x', temperature: '0.4', maxTokens: '1024', timeoutS: '60' });
    const none = fromWire({ ...wire, saved: false, provider_override: null, model_override: null, temperature: null, max_tokens: 2048, timeout_s: 120, parameters: {} });
    expect(toForm(none)).toEqual(DEFAULT_FORM);
  });

  it('is not dirty when untouched, dirty after a change, clean again after changing back', () => {
    const f = toForm(saved());
    expect(isDirty(f, saved())).toBe(false);
    expect(isDirty({ ...f, maxTokens: '2000' }, saved())).toBe(true);
    expect(isDirty({ ...f, enabled: false }, saved())).toBe(true);
    expect(isDirty({ ...f, maxTokens: '2000' }, saved())).toBe(true);
    expect(isDirty({ ...f, model: '  claude-x ' }, saved())).toBe(false); // spaces are not a change
  });

  it('accepts the backend limits and refuses outside them', () => {
    const ok = toForm(saved());
    expect(isValid(ok)).toBe(true);
    expect(isValid({ ...ok, temperature: '' })).toBe(true); // blank = the agent decides
    expect(validate({ ...ok, temperature: '3' }).temperature).toBeTruthy();
    expect(validate({ ...ok, temperature: 'abc' }).temperature).toBeTruthy();
    expect(validate({ ...ok, maxTokens: '255' }).maxTokens).toBeTruthy();
    expect(validate({ ...ok, maxTokens: '8193' }).maxTokens).toBeTruthy();
    expect(validate({ ...ok, maxTokens: '1000.5' }).maxTokens).toBeTruthy();
    expect(validate({ ...ok, maxTokens: '' }).maxTokens).toBeTruthy();
    expect(validate({ ...ok, timeoutS: '9' }).timeoutS).toBeTruthy();
    expect(validate({ ...ok, timeoutS: '901' }).timeoutS).toBeTruthy();
    expect(validate({ ...ok, model: 'x'.repeat(151) }).model).toBeTruthy();
    expect(isValid({ ...ok, maxTokens: '256', timeoutS: '10', temperature: '2' })).toBe(true);
  });

  it('builds the request: blanks become unset, numbers are numbers, parameters are kept', () => {
    const input = toInput({ enabled: false, provider: '', model: '  ', temperature: '', maxTokens: '4096', timeoutS: '30' }, saved());
    expect(input).toEqual({ enabled: false, providerOverride: null, modelOverride: null, temperature: null, maxTokens: 4096, timeoutS: 30, parameters: { keep: 'me' } });
  });

  it('never carries a secret field', () => {
    const keys = Object.keys(toWire(fromWire(wire)));
    expect(keys.some((k) => /key|secret|token$/i.test(k) && k !== 'max_tokens')).toBe(false);
  });
});
