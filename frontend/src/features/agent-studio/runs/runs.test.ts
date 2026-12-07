import { describe, expect, it } from 'vitest';
import { ApiError } from '@/api/errors';
import { choices, fieldErrors, fieldsOf, formatMs, initialValues, isActive, newKey, STATUS, STATUSES, toParams, validate, type Schema } from './runs';

// The real input schema of the Testing Agent, as GET /agents/testing-agent returns it.
const SCHEMA: Schema = {
  properties: {
    request: { description: 'Natural language test goal or requirements', title: 'Request', type: 'string' },
    max_items: { default: 5, maximum: 20, minimum: 1, title: 'Max Items', type: 'integer' },
  },
  required: ['request'],
};

describe('agent runs: states', () => {
  it('knows every backend state, and which are final', () => {
    expect(STATUSES.sort()).toEqual(['cancelled', 'completed', 'failed', 'queued', 'running', 'timed_out']);
    expect(STATUSES.filter((s) => isActive(s)).sort()).toEqual(['queued', 'running']);
    expect(STATUS.timed_out.final && STATUS.cancelled.final && STATUS.failed.final && STATUS.completed.final).toBe(true);
  });

  it('formats durations', () => {
    expect([null, undefined, 0, 640, 2400, 12_000, 75_000].map(formatMs)).toEqual(['—', '—', '0 ms', '640 ms', '2.4 s', '12 s', '1 m 15 s']);
  });
});

describe('agent runs: the input form from the real schema', () => {
  const fields = fieldsOf(SCHEMA);

  it('builds one field per property with the backend limits', () => {
    expect(fields).toEqual([
      { name: 'request', label: 'Request', hint: 'Natural language test goal or requirements', kind: 'text', required: true, min: undefined, max: undefined, default: undefined },
      { name: 'max_items', label: 'Max Items', hint: undefined, kind: 'integer', required: false, min: 1, max: 20, default: 5 },
    ]);
    expect(fieldsOf(null)).toEqual([]);
  });

  it('starts with the schema defaults', () => {
    expect(initialValues(fields)).toEqual({ request: '', max_items: '5' });
  });

  it('refuses a missing required field and values outside the limits', () => {
    expect(validate(fields, { request: '  ', max_items: '5' })).toEqual({ request: 'Required' });
    expect(validate(fields, { request: 'x', max_items: '0' })).toEqual({ max_items: 'At least 1' });
    expect(validate(fields, { request: 'x', max_items: '21' })).toEqual({ max_items: 'At most 20' });
    expect(validate(fields, { request: 'x', max_items: '2.5' })).toEqual({ max_items: 'A whole number' });
    expect(validate(fields, { request: 'x', max_items: 'abc' }).max_items).toBeTruthy();
    expect(validate(fields, { request: 'check it', max_items: '' })).toEqual({}); // optional
  });

  it('sends numbers as numbers, trims text and leaves blank optional fields out', () => {
    expect(toParams(fields, { request: '  check it ', max_items: '7' })).toEqual({ request: 'check it', max_items: 7 });
    expect(toParams(fields, { request: 'check it', max_items: '' })).toEqual({ request: 'check it' });
  });

  it('marks types it cannot fill in, instead of guessing', () => {
    const odd = fieldsOf({ properties: { tags: { type: 'array', title: 'Tags' }, note: { anyOf: [{ type: 'string' }, { type: 'null' }], title: 'Note' } } });
    expect(odd.map((f) => f.kind)).toEqual(['unsupported', 'text']);
    expect(toParams(odd, { note: 'hi' })).toEqual({ note: 'hi' });
  });
});

describe('agent runs: backend answers and duplicates', () => {
  it("shows the backend's own field messages for a refused input", () => {
    const body = { detail: [{ field: 'request', message: 'Field required' }, { field: 'max_items', message: 'Input should be less than or equal to 20' }] };
    expect(fieldErrors(new ApiError(422, 'x', body))).toEqual({ request: 'Field required', max_items: 'Input should be less than or equal to 20' });
    expect(fieldErrors(new ApiError(409, 'x', body))).toEqual({});
    expect(fieldErrors(new ApiError(422, 'x', { detail: 'plain text' }))).toEqual({});
    expect(fieldErrors(new Error('network'))).toEqual({});
  });

  it('makes a new key each time, so one attempt can be repeated safely and a new one cannot collide', () => {
    expect(newKey()).not.toEqual(newKey());
    expect(newKey().length).toBeGreaterThan(8);
  });

  it('lists available agents first (then by name) and marks planned, disabled and check-only ones as not runnable', () => {
    const list = choices([
      { id: 'remediation', name: 'Remediation Agent', built: false, state: 'disabled', lastEvent: 'Planned' },
      { id: 'testing', name: 'Testing Agent', built: true, state: 'disabled', lastEvent: 'Needs an AI key' },
      { id: 'policy', name: 'Policy Engine', built: true, state: 'idle', lastEvent: null },
      { id: 'orchestrator', name: 'Orchestrator Agent', built: true, state: 'idle', lastEvent: null, runnable: false },
    ]);
    expect(list.map((c) => [c.id, c.executable, c.why])).toEqual([
      ['policy', true, null],
      ['orchestrator', false, 'Runs inside checks'],
      ['remediation', false, 'Planned'],
      ['testing', false, 'Needs an AI key'],
    ]);
  });
});
