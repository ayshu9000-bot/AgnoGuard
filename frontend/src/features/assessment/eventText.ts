import type { ExecutionEventItem } from '@/types/autonomous';
import { formatAgentName } from './WorkflowArchitectureGraph';

/** How a step ended, for the eye: done, waiting for someone, a problem, or just information. */
export type StepTone = 'done' | 'waiting' | 'problem' | 'info';

export interface PlainStep {
  key: string;
  time: string;
  agent: string;
  text: string;
  detail: string | null;
  tone: StepTone;
  durationMs: number | null;
}

type D = Record<string, unknown>;
const str = (v: unknown) => (typeof v === 'string' && v.trim() ? v : null);
const num = (v: unknown) => (typeof v === 'number' ? v : null);
const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);

/** Events that repeat another one in the log; left out of the plain view. */
const DUPLICATES = new Set(['organization_skipped', 'governance_verdict_rendered', 'orchestrator_intake_started', 'tool.started']);

function toneOf(ev: ExecutionEventItem): StepTone {
  const s = (ev.status || '').toLowerCase();
  if (ev.severity === 'error' || ['failed', 'error'].includes(s)) return 'problem';
  if (['awaiting_approval', 'blocked', 'waiting', 'paused'].includes(s)) return 'waiting';
  if (['completed', 'passed', 'approved', 'done', 'created'].includes(s)) return 'done';
  return 'info';
}

/** One sentence for one event, or null when the event adds nothing a person needs. */
export function describeEvent(ev: ExecutionEventItem): Omit<PlainStep, 'key' | 'time' | 'agent' | 'durationMs'> | null {
  const d = (ev.details ?? {}) as D;
  const tone = toneOf(ev);
  if (DUPLICATES.has(ev.eventType)) return null;
  switch (ev.eventType) {
    case 'assessment.created':
      return { text: `Assessment started${str(d.productName) ? ` for ${d.productName}` : ''}`, detail: str(d.taskPrompt), tone: 'done' };
    case 'source.validation.completed':
      return { text: `Uploaded app checked${str(d.sourceType) ? ` (${String(d.sourceType).toUpperCase()})` : ''}: ready to test`, detail: null, tone };
    case 'orchestrator.plan.generated': {
      const missing = list(d.missingPrerequisites);
      return {
        text: `Plan made: ${num(d.taskCount) ?? '?'} tasks${list(d.domains).length ? ` for ${list(d.domains).join(', ').toUpperCase()}` : ''}`,
        detail: missing.length ? `Missing: ${missing.join('; ')}` : null,
        tone: missing.length ? 'waiting' : 'done',
      };
    }
    case 'approval.requested':
      return { text: 'Waiting for your approval to start testing', detail: 'An admin must press Approve at the top of this panel.', tone: 'waiting' };
    case 'approval.decided':
      return { text: `Approval ${String(ev.status) === 'approved' ? 'given' : String(ev.status)}`, detail: null, tone };
    case 'agent.started':
      return { text: `Started: ${str(d.stage) ?? 'work'}`, detail: null, tone: 'info' };
    case 'agent.completed':
      return { text: `Finished: ${str(d.stage) ?? 'work'}`, detail: str(d.summary), tone: 'done' };
    case 'agent.failed':
      return { text: `Failed: ${str(d.stage) ?? 'work'}`, detail: str(d.error), tone: 'problem' };
    case 'agent.skipped':
      return { text: `Skipped: ${str(d.stage) ?? 'not needed'}`, detail: str(d.reason), tone: 'info' };
    case 'model.invoked':
      return tone === 'problem'
        ? { text: 'AI call failed', detail: str(d.error), tone }
        : { text: `Asked the AI${str(d.model) ? ` (${d.model})` : ''}`, detail: d.simulated ? 'Simulated reply, not a real model' : null, tone: d.simulated ? 'waiting' : 'done' };
    case 'tool.executed': {
      const failed = (num(d.failed) ?? 0) + (num(d.errors) ?? 0);
      const parts = [num(d.results) != null && `${d.results} result(s)`, failed && `${failed} failed`].filter(Boolean).join(', ');
      return { text: `Ran ${str(d.tool) ?? 'a tool'}${parts ? `: ${parts}` : ''}`, detail: str(d.detail) ?? str(d.summary), tone: failed ? 'problem' : tone };
    }
    case 'tool.failed':
      return { text: `${str(d.tool) ?? 'Tool'} failed`, detail: str(d.error), tone: 'problem' };
    case 'application_profile_synthesized':
      return { text: 'App analysed', detail: [str(d.architecture_type), str(d.primary_language)].filter(Boolean).join(' · ') || null, tone: 'done' };
    case 'sandbox_manager_evaluated':
      return { text: `App sandbox: ${String(d.status ?? 'checked').replace(/_/g, ' ')}`, detail: null, tone: 'info' };
    case 'qa_discovery_completed':
      return { text: 'Found what can be tested', detail: list(d.discovered_capabilities).join(', ') || null, tone: 'done' };
    case 'qa_plan_generated':
      return { text: `Test plan: ${num(d.planned_checks_count) ?? '?'} check(s)`, detail: null, tone: 'done' };
    case 'evidence_audit_completed':
      return { text: d.audit_passed ? 'Evidence checked: complete and untampered' : 'Evidence check found problems', detail: null, tone: d.audit_passed ? 'done' : 'problem' };
    case 'governance.verdict': {
      const v = String(d.verdict ?? ev.status ?? '').toUpperCase();
      return { text: `Verdict: ${v}`, detail: list(d.reasons).join(' ') || null, tone: v === 'PASS' ? 'done' : v === 'FAIL' ? 'problem' : 'waiting' };
    }
    case 'assessment.completed':
      return { text: 'Assessment finished', detail: str(d.verdict) ? `Verdict: ${String(d.verdict).toUpperCase()}` : null, tone: 'done' };
    default: {
      // Organisation summaries like security_execution_completed: passed / failed / blocked.
      if (ev.eventType.endsWith('_execution_completed')) {
        const p = num(d.passed) ?? 0, f = num(d.failed) ?? 0, b = num(d.blocked) ?? 0;
        return { text: `Checks done: ${p} passed, ${f} failed, ${b} couldn't run`, detail: null, tone: f ? 'problem' : b ? 'waiting' : 'done' };
      }
      return { text: ev.eventType.replace(/[._]/g, ' '), detail: str(d.summary) ?? str(d.message) ?? str(d.error), tone };
    }
  }
}

/** What the run is waiting on right now: only its latest step can be that; earlier ones are history. */
export function currentWaitingStep(steps: readonly PlainStep[]): PlainStep | undefined {
  const last = steps[steps.length - 1];
  return last?.tone === 'waiting' ? last : undefined;
}

/** The run in plain words: setup events collapsed, duplicates dropped, in order. */
export function plainSteps(events: readonly ExecutionEventItem[]): PlainStep[] {
  const sorted = [...events].sort((a, b) => a.seq - b.seq);
  const out: PlainStep[] = [];
  const time = (ev: ExecutionEventItem) => (ev.timestamp ? new Date(ev.timestamp).toLocaleTimeString() : '');
  for (let i = 0; i < sorted.length; i++) {
    const ev = sorted[i];
    // "agent selected" ×N and "task assigned" ×N become one line each.
    if (ev.eventType === 'agent.selected' || ev.eventType === 'task.assigned') {
      const group = [ev];
      while (i + 1 < sorted.length && sorted[i + 1].eventType === ev.eventType) group.push(sorted[++i]);
      const names = ev.eventType === 'agent.selected'
        ? group.map((g) => formatAgentName(g.agentId ?? ''))
        : group.map((g) => `${String((g.details as D)?.title ?? 'task')} (${formatAgentName(g.agentId ?? '')})`);
      out.push({
        key: `g${ev.seq}`,
        time: time(ev),
        agent: 'Orchestrator Agent',
        text: ev.eventType === 'agent.selected' ? `Chose ${group.length} agent(s)` : `Planned ${group.length} task(s)`,
        detail: names.join(' · '),
        tone: 'done',
        durationMs: null,
      });
      continue;
    }
    const plain = describeEvent(ev);
    if (!plain) continue;
    out.push({ key: String(ev.seq), time: time(ev), agent: ev.agentId ? formatAgentName(ev.agentId) : 'System', durationMs: ev.durationMs ?? null, ...plain });
  }
  return out;
}
