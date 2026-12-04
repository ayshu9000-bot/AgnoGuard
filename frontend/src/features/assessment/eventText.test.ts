import { describe, expect, it } from 'vitest';
import type { ExecutionEventItem } from '@/types/autonomous';
import { plainSteps } from './eventText';

let seq = 0;
const ev = (eventType: string, agentId: string | null, status: string, details: Record<string, unknown> = {}, severity = 'info'): ExecutionEventItem =>
  ({ seq: ++seq, eventType, agentId, status, severity, details, timestamp: '2026-11-30T19:22:20Z', durationMs: null }) as unknown as ExecutionEventItem;

// Shaped like a real run (assessment of an APK with no AI credit).
const RUN = [
  ev('assessment.created', 'orchestrator-agent', 'created', { productName: '1qert', taskPrompt: 'Perform complete QA testing' }),
  ev('agent.selected', 'orchestrator-agent', 'selected'),
  ev('agent.selected', 'qa-lead', 'selected'),
  ev('task.assigned', 'qa-lead', 'planned', { title: 'Application & Requirements Analysis' }),
  ev('task.assigned', 'policy-engine', 'planned', { title: 'Policy Evaluation & Release Passport' }),
  ev('approval.requested', 'policy-engine', 'awaiting_approval'),
  ev('model.invoked', 'orchestrator-agent', 'failed', { error: 'ollama completion failed: HTTP 404' }, 'error'),
  ev('tool.started', 'qa-lead', 'running', { tool: 'pytest' }),
  ev('tool.executed', 'qa-lead', 'completed', { tool: 'pytest', results: 1, failed: 0, errors: 0, detail: 'No application tests found' }),
  ev('qa_execution_completed', 'qa-lead', 'info', { passed: 1, failed: 0, blocked: 1 }),
  ev('governance_verdict_rendered', 'policy-engine', 'info', { verdict: 'inconclusive' }),
  ev('governance.verdict', 'policy-engine', 'inconclusive', { verdict: 'inconclusive', reasons: ['1 check(s) could not run (ui).'] }),
];

describe('plainSteps', () => {
  const steps = plainSteps(RUN);
  const texts = steps.map((s) => s.text);

  it('collapses setup and drops duplicates', () => {
    expect(texts).toContain('Chose 2 agent(s)');
    expect(texts).toContain('Planned 2 task(s)');
    expect(texts.filter((t) => t.startsWith('Verdict'))).toHaveLength(1);
    expect(texts.some((t) => t.includes('started') && t.includes('pytest'))).toBe(false); // tool.started is folded into the result
  });

  it('says plainly what needs a person and what went wrong', () => {
    expect(steps.find((s) => s.text.startsWith('Waiting for your approval'))?.tone).toBe('waiting');
    const ai = steps.find((s) => s.text === 'AI call failed');
    expect(ai?.tone).toBe('problem');
    expect(ai?.detail).toContain('404');
    expect(steps.find((s) => s.text.startsWith('Checks done'))?.text).toBe("Checks done: 1 passed, 0 failed, 1 couldn't run");
    expect(steps.find((s) => s.text.startsWith('Verdict'))).toMatchObject({ text: 'Verdict: INCONCLUSIVE', tone: 'waiting' });
  });
});
