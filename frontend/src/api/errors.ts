export class BackendNotConfiguredError extends Error {
  constructor() {
    super('No AgnoGuard backend is configured. Set VITE_API_BASE_URL to connect this interface.');
    this.name = 'BackendNotConfiguredError';
  }
}

export class NetworkError extends Error {
  constructor() {
    super('The AgnoGuard API could not be reached.');
    this.name = 'NetworkError';
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export type ErrorKind = 'not-configured' | 'auth' | 'forbidden' | 'not-found' | 'rejected' | 'server' | 'network' | 'unknown';

export interface DescribedError {
  kind: ErrorKind;
  title: string;
  message: string;
}

export function describeError(error: unknown): DescribedError {
  if (error instanceof BackendNotConfiguredError) {
    return {
      kind: 'not-configured',
      title: 'Backend not connected',
      message: 'Set VITE_API_BASE_URL to connect this interface to the AgnoGuard API.',
    };
  }
  if (error instanceof NetworkError) {
    return {
      kind: 'network',
      title: 'Cannot reach AgnoGuard',
      message: 'The API did not respond. Check that the backend is running and reachable.',
    };
  }
  if (error instanceof ApiError) {
    if (error.status === 401)
      return { kind: 'auth', title: 'Sign-in required', message: 'Your session has expired or you are not signed in.' };
    if (error.status === 403)
      return {
        kind: 'forbidden',
        title: 'Permission denied',
        message: 'Your role does not allow this action. Contact an AgnoGuard administrator.',
      };
    if (error.status === 404) return { kind: 'not-found', title: 'Not found', message: error.message };
    if (error.status === 409 || error.status === 422)
      return { kind: 'rejected', title: 'Request rejected', message: error.message };
    if (error.status >= 500) return { kind: 'server', title: 'AgnoGuard API error', message: error.message };
    return { kind: 'rejected', title: 'Request failed', message: error.message };
  }
  return {
    kind: 'unknown',
    title: 'Unexpected error',
    message: error instanceof Error ? error.message : 'Something went wrong.',
  };
}

/** Retry only transient failures; never retry configuration, auth or validation errors. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof BackendNotConfiguredError) return false;
  if (error instanceof ApiError && error.status < 500) return false;
  return failureCount < 2;
}
