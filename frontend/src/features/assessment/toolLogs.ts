import { useQuery } from '@tanstack/react-query';
import { apiRequest } from '@/api/client';
import { endpoints } from '@/api/endpoints';

/** GET /assessments/{id}/tool-logs: every check run of the assessment, its output, and its test results. */
export interface ToolLogFile {
  name: string;
  label: string;
  content: string;
}

export interface ToolRun {
  runId: string;
  /** The plan task (workflow node) that ran it; null when it can't be matched to one. */
  taskId: string | null;
  capability: string;
  tool: string;
  status: string;
  statusDetail: string | null;
  error: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  logs: ToolLogFile[];
}

export interface ToolTestResult {
  id: string;
  runId: string;
  tool: string;
  capability: string;
  name: string;
  status: string;
  severity: string;
  description: string | null;
  error: string | null;
  durationMs: number | null;
  createdAt: string | null;
}

export interface ToolLogs {
  items: ToolRun[];
  tests: ToolTestResult[];
  summary: { passed: number; running: number; failed: number; blocked: number; total: number };
}

/** Refetched whenever `revision` changes (pass the number of execution events). */
export const useToolLogs = (assessmentId: string, revision: number) =>
  useQuery({
    queryKey: ['assessments', assessmentId, 'tool-logs', revision] as const,
    queryFn: ({ signal }) => apiRequest<ToolLogs>(endpoints.assessmentToolLogs(assessmentId), { signal }),
    placeholderData: (prev) => prev,
    staleTime: 5_000,
  });

/** One log tab per log file; a run without files gets one tab with its status or error. */
export function logTabs(runs: readonly ToolRun[]) {
  return runs.flatMap((run) =>
    run.logs.length === 0
      ? [{ key: run.runId, label: `${run.tool} (${run.capability})`, status: run.status, error: run.error, content: run.error || run.statusDetail || 'Waiting for tool output…' }]
      : run.logs.map((lf) => ({
          key: `${run.runId}-${lf.name}`,
          label: lf.label || lf.name,
          status: run.status,
          error: run.error,
          content: lf.content || run.error || 'No log lines recorded yet.',
        })),
  );
}
