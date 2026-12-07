import { env } from '@/config/env';
import { ApiError, BackendNotConfiguredError, NetworkError } from './errors';

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

interface RequestOptions {
  method?: Method;
  /** JSON body, or FormData for file uploads. */
  body?: unknown;
  signal?: AbortSignal;
  /** 'text' returns the body as a plain string (e.g. logs). */
  responseType?: 'json' | 'text';
  /** Extra request headers, e.g. Idempotency-Key. */
  headers?: Record<string, string>;
}

/**
 * Single entry point for AgnoGuard API calls.
 *
 * No tokens or secrets are stored in the frontend; authorisation is enforced by
 * the backend. The X-AgnoGuard-Client header lets the API reject cross-site
 * requests from other websites.
 */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = apiUrl(path);
  const isForm = options.body instanceof FormData;
  const isString = typeof options.body === 'string';
  const hasBody = options.body !== undefined;

  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? 'GET',
      credentials: 'include',
      signal: options.signal,
      headers: {
        Accept: 'application/json',
        'X-AgnoGuard-Client': 'web',
        ...options.headers,
        ...(hasBody && !isForm ? { 'Content-Type': 'application/json' } : {}),
      },
      body: isForm
        ? (options.body as FormData)
        : isString
          ? (options.body as string)
          : hasBody
            ? JSON.stringify(options.body)
            : undefined,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new NetworkError();
  }

  if (!response.ok) {
    let detail: unknown;
    try {
      detail = await response.json();
    } catch {
      detail = undefined;
    }
    throw new ApiError(response.status, extractMessage(detail) ?? `Request failed (${response.status}).`, detail);
  }

  if (response.status === 204) return undefined as T;
  if (options.responseType === 'text') return (await response.text()) as T;
  return (await response.json()) as T;
}

export function apiUrl(path: string): string {
  if (!env.apiBaseUrl) throw new BackendNotConfiguredError();
  return `${env.apiBaseUrl}${path}`;
}

/** FastAPI error bodies: `{ detail: "..." }` or validation errors `{ detail: [{ msg }] }`. */
function extractMessage(detail: unknown): string | undefined {
  if (!detail || typeof detail !== 'object') return undefined;
  const record = detail as Record<string, unknown>;
  if (typeof record.detail === 'string') return record.detail;
  if (Array.isArray(record.detail)) {
    const first = record.detail[0] as { msg?: unknown } | undefined;
    if (first && typeof first.msg === 'string') return first.msg.replace(/^Value error, /, '');
  }
  if (typeof record.message === 'string') return record.message;
  return undefined;
}
