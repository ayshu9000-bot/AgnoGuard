import { describe, expect, it } from 'vitest';
import { ANCHOR, resolveAction } from './answerActions';

describe('resolveAction', () => {
  it('scrolls to the section the action is about', () => {
    expect(resolveAction('answer')).toEqual({ type: 'scroll', id: ANCHOR.answer });
    expect(resolveAction('target')).toEqual({ type: 'scroll', id: ANCHOR.target });
    expect(resolveAction('sandbox')).toEqual({ type: 'scroll', id: ANCHOR.sandbox });
  });
  it('starts the app when it was stopped', () => {
    expect(resolveAction('start-app')).toEqual({ type: 'start-app' });
  });
  it('opens settings for the test account', () => {
    expect(resolveAction('settings')).toEqual({ type: 'settings' });
  });
  it('opens a run only when there is one', () => {
    expect(resolveAction('run', { key: 'ui', runId: 'run_1' })).toEqual({ type: 'open-run', runId: 'run_1' });
    expect(resolveAction('run', { key: 'ui', runId: null })).toEqual({ type: 'none' });
  });
  it('re-runs the check it belongs to', () => {
    expect(resolveAction('rerun', { key: 'api', runId: null })).toEqual({ type: 'rerun', capability: 'api' });
    expect(resolveAction('rerun')).toEqual({ type: 'none' });
  });
});
