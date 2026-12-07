import { describe, expect, it } from 'vitest';
import type { AgentSummary } from '@/types/domain';
import {
  availability,
  categoriesIn,
  countByAvailability,
  developmentStatus,
  enabled,
  filterAgents,
  isFiltered,
  isShared,
  NO_FILTERS,
  onPlatform,
  organizationOf,
  runtimeStatus,
} from './registry';

// Shaped like the real GET /agents response (backend/app/agents.py listing).
const agent = (over: Partial<AgentSummary>): AgentSummary => ({
  id: 'a', name: 'A', category: 'testing', state: 'idle', currentObjective: null, assessmentId: null, productName: null,
  startedAt: null, lastEvent: null, built: true, usesAi: false, summary: 'Does a thing.', rule: 'Fixed code.', inspiredBy: null, ...over,
});

const LIST: AgentSummary[] = [
  agent({ id: 'policy', name: 'Policy Engine', category: 'security', usesAi: false }),
  agent({ id: 'testing', name: 'Testing Agent', category: 'planning', usesAi: true, state: 'disabled', lastEvent: 'Needs an AI key' }),
  agent({ id: 'remediation', name: 'Remediation Agent', category: 'security', built: false, state: 'disabled', lastEvent: 'Planned', inspiredBy: 'Amazon Q Developer' }),
  agent({ id: 'orchestrator', name: 'Orchestrator', category: 'planning', state: 'running', currentObjective: 'Running the api check' }),
];

describe('agent registry rules', () => {
  it('Planned beats Disabled: a planned agent is never shown as disabled', () => {
    expect(availability(LIST[2])).toBe('planned');
  });

  it('a built agent the backend marks disabled is Disabled; idle and running are Available', () => {
    expect(availability(LIST[1])).toBe('disabled');
    expect(availability(LIST[0])).toBe('available');
    expect(availability(LIST[3])).toBe('available');
  });

  it('enabled is true or false for built agents and null for planned ones', () => {
    expect(LIST.map(enabled)).toEqual([true, false, null, true]);
  });

  it('lists Available first, then Disabled, then Planned, each by name', () => {
    expect(filterAgents(LIST, NO_FILTERS).map((a) => a.id)).toEqual(['orchestrator', 'policy', 'testing', 'remediation']);
  });

  it('filters by category and availability together', () => {
    expect(filterAgents(LIST, { ...NO_FILTERS, category: 'security' }).map((a) => a.id)).toEqual(['policy', 'remediation']);
    expect(filterAgents(LIST, { query: '', category: 'security', status: 'planned' }).map((a) => a.id)).toEqual(['remediation']);
  });

  it('searches name, summary, rule and the AWS source, ignoring case', () => {
    expect(filterAgents(LIST, { ...NO_FILTERS, query: 'AMAZON q' }).map((a) => a.id)).toEqual(['remediation']);
    expect(filterAgents(LIST, { ...NO_FILTERS, query: 'orchestr' }).map((a) => a.id)).toEqual(['orchestrator']);
    expect(filterAgents(LIST, { ...NO_FILTERS, query: 'zzz' })).toEqual([]);
  });

  it('counts per availability and reports which categories exist', () => {
    expect(countByAvailability(LIST)).toEqual({ all: 4, available: 2, disabled: 1, planned: 1 });
    expect(categoriesIn(LIST)).toEqual(['planning', 'security']);
  });

  it('knows when a filter is on', () => {
    expect(isFiltered(NO_FILTERS)).toBe(false);
    expect(isFiltered({ ...NO_FILTERS, query: ' x ' })).toBe(true);
    expect(isFiltered({ ...NO_FILTERS, status: 'planned' })).toBe(true);
    expect(isFiltered({ ...NO_FILTERS, organization: 'qa' })).toBe(true);
    expect(isFiltered({ ...NO_FILTERS, runtimeStatus: 'DISABLED' })).toBe(true);
  });

  it('derives developmentStatus, runtimeStatus, and organization filters accurately', () => {
    expect(developmentStatus(LIST[0])).toBe('VERIFIED');
    expect(developmentStatus(LIST[2])).toBe('PLANNED');
    expect(runtimeStatus(LIST[0])).toBe('ENABLED');
    expect(runtimeStatus(LIST[1])).toBe('UNAVAILABLE');
    expect(runtimeStatus(LIST[2])).toBe('UNAVAILABLE');
    expect(runtimeStatus(LIST[3])).toBe('RUNNING');
    expect(organizationOf(LIST[0])).toBe('security');
    expect(filterAgents(LIST, { ...NO_FILTERS, organization: 'security' }).map((a) => a.id)).toEqual(['policy', 'remediation']);
    expect(filterAgents(LIST, { ...NO_FILTERS, runtimeStatus: 'RUNNING' }).map((a) => a.id)).toEqual(['orchestrator']);
  });
});

describe('platforms', () => {
  const ALL = ['web', 'mobile'];
  it('lists an agent only under the platforms it names', () => {
    const mobile = agent({ platforms: ['mobile'] });
    expect(onPlatform(mobile, 'mobile', ALL)).toBe(true);
    expect(onPlatform(mobile, 'web', ALL)).toBe(false);
    expect(isShared(mobile, ALL)).toBe(false);
  });
  it('treats an agent that names no platform as shared', () => {
    const old = agent({});
    expect(onPlatform(old, 'web', ALL) && onPlatform(old, 'mobile', ALL)).toBe(true);
    expect(isShared(old, ALL)).toBe(true);
    expect(isShared(agent({ platforms: ['web', 'mobile'] }), ALL)).toBe(true);
  });
});
