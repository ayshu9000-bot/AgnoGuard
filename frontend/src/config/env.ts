/**
 * Runtime configuration. Only non-secret values belong here — everything in
 * import.meta.env is embedded into the public JavaScript bundle.
 */
const rawBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim();

export const env = {
  /** AgnoGuard backend base URL, or null when no backend is configured. */
  apiBaseUrl: rawBaseUrl ? rawBaseUrl.replace(/\/+$/, '') : null,
  /**
   * Development-only switch for clearly labelled sample data and simulated runs.
   * Never active in production builds, and never used when a backend is configured.
   */
  sampleDataEnabled: import.meta.env.DEV && import.meta.env.VITE_ENABLE_SAMPLE_DATA === 'true',
} as const;
