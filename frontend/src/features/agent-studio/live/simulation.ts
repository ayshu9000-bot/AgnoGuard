/**
 * ─────────────────────────────────────────────────────────────────────────────
 *  DEVELOPMENT SIMULATION — NOT REAL EXECUTION
 * ─────────────────────────────────────────────────────────────────────────────
 * A fixed, scripted event sequence used to develop the Live Execution UI when no
 * backend is available. It is only reachable when VITE_ENABLE_SAMPLE_DATA=true in
 * a development build, and the UI labels every simulated run as "Simulated".
 * No agents, models or tools are invoked.
 */

type Step = [atMs: number, event: Record<string, unknown>];

const GRAPH = {
  nodes: [
    {
      id: 'planning',
      label: 'Planning Agent',
      kind: 'agent',
      role: 'planning',
      details: {
        objective: 'Propose an assessment plan for UI, API and security risk',
        productName: 'Simulated · ShopFlow',
        modelId: 'claude-opus-5-5',
        temperature: 0.2,
        maxOutputTokens: 4096,
        tools: ['repo-inspector'],
        mcpServers: [],
      },
    },
    {
      id: 'testing',
      label: 'Testing Agent',
      kind: 'agent',
      role: 'testing',
      details: {
        objective: 'Run the regression suite against build 4f2c1a',
        productName: 'Simulated · ShopFlow',
        modelId: 'claude-sonnet-5-5',
        temperature: 0,
        maxOutputTokens: 4096,
        tools: ['unit-test-runner', 'e2e-browser-tests'],
        mcpServers: [],
      },
    },
    {
      id: 'security',
      label: 'Security Agent',
      kind: 'agent',
      role: 'security',
      details: {
        objective: 'Static analysis and dependency audit',
        productName: 'Simulated · ShopFlow',
        modelId: 'claude-opus-5-5',
        temperature: 0,
        maxOutputTokens: 4096,
        tools: ['sast-scanner', 'dependency-scanner'],
        mcpServers: ['issue-tracker'],
      },
    },
    { id: 'evidence', label: 'Evidence collection', kind: 'evidence', details: { productName: 'Simulated · ShopFlow' } },
    {
      id: 'policy',
      label: 'Policy engine',
      kind: 'policy',
      details: { objective: 'Evaluate release-readiness-v1', productName: 'Simulated · ShopFlow' },
    },
  ],
  edges: [
    { source: 'planning', target: 'testing' },
    { source: 'planning', target: 'security' },
    { source: 'testing', target: 'evidence' },
    { source: 'security', target: 'evidence' },
    { source: 'evidence', target: 'policy' },
  ],
};

const SCRIPT: Step[] = [
  [0, { type: 'execution.started', assessmentId: 'SIMULATED-RUN', graph: GRAPH }],
  [300, { type: 'assessment.status', status: 'planning' }],
  [600, { type: 'node.status', nodeId: 'planning', status: 'planning', message: 'Analysing product context and objectives' }],
  [1500, { type: 'tool.started', nodeId: 'planning', callId: 'c1', toolName: 'repo-inspector', input: '{"scope":"changed-modules"}' }],
  [3000, { type: 'tool.finished', callId: 'c1', outcome: 'succeeded', output: '12 changed modules across 3 services' }],
  [3300, { type: 'log', level: 'info', nodeId: 'planning', message: 'Proposed plan: regression tests, SAST, dependency audit' }],
  [3600, { type: 'node.status', nodeId: 'planning', status: 'completed', tokens: { input: 3120, output: 840 } }],
  [3700, { type: 'assessment.status', status: 'running' }],
  [3800, { type: 'handoff', fromNodeId: 'planning', toNodeId: 'testing', summary: 'Run regression suite against build 4f2c1a' }],
  [3900, { type: 'handoff', fromNodeId: 'planning', toNodeId: 'security', summary: 'Static analysis and dependency audit' }],
  [4000, { type: 'node.status', nodeId: 'testing', status: 'running', message: 'Executing regression suite' }],
  [4100, { type: 'node.status', nodeId: 'security', status: 'running', message: 'Starting static analysis' }],
  [4500, { type: 'tool.started', nodeId: 'testing', callId: 'c2', toolName: 'unit-test-runner', input: '{"suite":"regression"}' }],
  [4700, { type: 'tool.started', nodeId: 'security', callId: 'c3', toolName: 'sast-scanner', input: '{"paths":["src/"]}' }],
  [7000, { type: 'tool.finished', callId: 'c3', outcome: 'failed', error: 'Scanner adapter timed out after 120s' }],
  [7100, { type: 'log', level: 'error', nodeId: 'security', message: 'sast-scanner failed: adapter timeout' }],
  [7300, { type: 'node.status', nodeId: 'security', status: 'running', attempt: 2, message: 'Retrying sast-scanner (attempt 2 of 2)' }],
  [7400, { type: 'tool.started', nodeId: 'security', callId: 'c4', toolName: 'sast-scanner', input: '{"paths":["src/"]}' }],
  [9500, { type: 'tool.finished', callId: 'c2', outcome: 'succeeded', output: '412 passed, 0 failed, coverage 81.4%' }],
  [9700, { type: 'node.status', nodeId: 'testing', status: 'completed', tokens: { input: 5210, output: 1290 } }],
  [9800, { type: 'handoff', fromNodeId: 'testing', toNodeId: 'evidence', summary: 'test-report, coverage-report' }],
  [10500, { type: 'tool.finished', callId: 'c4', outcome: 'succeeded', output: '1 high, 2 medium findings' }],
  [10550, { type: 'finding.recorded', nodeId: 'security', callId: 'c4', findingId: 'SIM-F-1', severity: 'high', title: 'SQL query built from unvalidated request parameter' }],
  [10600, { type: 'finding.recorded', nodeId: 'security', callId: 'c4', findingId: 'SIM-F-2', severity: 'medium', title: 'Session cookie missing SameSite attribute' }],
  [10650, { type: 'finding.recorded', nodeId: 'security', callId: 'c4', findingId: 'SIM-F-3', severity: 'medium', title: 'Verbose error responses expose stack traces' }],
  [10700, { type: 'tool.started', nodeId: 'security', callId: 'c5', toolName: 'dependency-scanner' }],
  [12000, { type: 'tool.finished', callId: 'c5', outcome: 'succeeded', output: '0 critical vulnerabilities' }],
  [12300, { type: 'node.status', nodeId: 'security', status: 'completed', tokens: { input: 6480, output: 1710 } }],
  [12400, { type: 'handoff', fromNodeId: 'security', toNodeId: 'evidence', summary: 'sast-report, sca-report, 3 findings' }],
  [12600, { type: 'node.status', nodeId: 'evidence', status: 'running' }],
  [13500, { type: 'log', level: 'info', nodeId: 'evidence', message: '4 of 4 required artifacts recorded' }],
  [13800, { type: 'node.status', nodeId: 'evidence', status: 'completed' }],
  [13900, { type: 'handoff', fromNodeId: 'evidence', toNodeId: 'policy', summary: 'Evidence bundle complete' }],
  [14000, { type: 'node.status', nodeId: 'policy', status: 'running', message: 'Evaluating release-readiness-v1' }],
  [15000, { type: 'log', level: 'warn', nodeId: 'policy', message: '1 high-severity finding exceeds threshold (max 0)' }],
  [15300, { type: 'node.status', nodeId: 'policy', status: 'completed' }],
  [15400, { type: 'assessment.status', status: 'completed', verdict: 'fail', message: '1 high-severity finding exceeds the release threshold' }],
];

/** Plays the script through `emit`. Returns a cancel function. */
export function runSimulation(emit: (raw: unknown) => void, onDone: () => void): () => void {
  const timers = SCRIPT.map(([at, event], index) =>
    window.setTimeout(() => {
      emit({ id: `sim-${index + 1}`, ts: new Date().toISOString(), ...event });
      if (index === SCRIPT.length - 1) onDone();
    }, at),
  );
  return () => timers.forEach((t) => window.clearTimeout(t));
}
