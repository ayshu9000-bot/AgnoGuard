import { useEffect, useReducer, useState } from 'react';
import { apiUrl } from '@/api/client';
import { endpoints } from '@/api/endpoints';
import { env } from '@/config/env';
import { TERMINAL_RUN_STATUSES } from '@/types/domain';
import { executionEventSchema } from './events';
import { executionReducer, initialExecutionState } from './reducer';
import { runSimulation } from './simulation';

export type StreamSource = { kind: 'live'; assessmentId: string } | { kind: 'simulated'; runId: number } | null;

export type ConnectionState = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed' | 'error';

function sourceKey(source: StreamSource): string {
  if (!source) return 'none';
  return source.kind === 'live' ? `live:${source.assessmentId}` : `sim:${source.runId}`;
}

/**
 * Subscribes to the orchestrator's execution events for one assessment via
 * Server-Sent Events (EventSource, with the session cookie). Each event is
 * schema-validated before it reaches the reducer.
 */
export function useExecutionStream(source: StreamSource) {
  const [state, dispatch] = useReducer(executionReducer, initialExecutionState);
  const [connection, setConnection] = useState<ConnectionState>('idle');
  const [error, setError] = useState<string | null>(null);
  const key = sourceKey(source);

  useEffect(() => {
    dispatch({ type: 'reset' });
    setError(null);

    if (key === 'none') {
      setConnection('idle');
      return;
    }

    const accept = (raw: unknown): boolean => {
      const parsed = executionEventSchema.safeParse(raw);
      if (!parsed.success) {
        dispatch({ type: 'rejected' });
        return false;
      }
      dispatch({ type: 'event', event: parsed.data });
      return parsed.data.type === 'assessment.status' && TERMINAL_RUN_STATUSES.has(parsed.data.status);
    };

    if (key.startsWith('sim:')) {
      if (!env.sampleDataEnabled) {
        setConnection('error');
        setError('Simulation is only available in development with VITE_ENABLE_SAMPLE_DATA=true.');
        return;
      }
      setConnection('open');
      return runSimulation(accept, () => setConnection('closed'));
    }

    const assessmentId = key.slice('live:'.length);
    if (!env.apiBaseUrl) {
      setConnection('error');
      setError('No backend is configured.');
      return;
    }

    setConnection('connecting');
    const stream = new EventSource(apiUrl(endpoints.assessmentEvents(assessmentId)), { withCredentials: true });

    stream.onopen = () => setConnection('open');
    stream.onmessage = (message: MessageEvent<string>) => {
      let raw: unknown;
      try {
        raw = JSON.parse(message.data);
      } catch {
        dispatch({ type: 'rejected' });
        return;
      }
      // Close once the run is terminal so EventSource does not reconnect and replay.
      if (accept(raw)) {
        stream.close();
        setConnection('closed');
      }
    };
    stream.onerror = () => {
      if (stream.readyState === EventSource.CLOSED) {
        setConnection('error');
        setError('The execution event stream was closed. Check the assessment ID and your permissions.');
      } else {
        setConnection('reconnecting');
      }
    };

    return () => stream.close();
  }, [key]);

  return { state, connection, error };
}
