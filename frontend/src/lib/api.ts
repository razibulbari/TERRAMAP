/**
 * Minimal API client for the foundation build.
 *
 * Only health and version endpoints exist in Mission 003. Catalogue, layer
 * and analysis calls are added with the generated OpenAPI client in Phase 2.
 */

const BASE = "/api/v1";

export type HealthResponse = { status: string };

export type VersionResponse = {
  app: string;
  environment: string;
  api: string;
};

export type ReadinessResponse = {
  db: boolean;
  storage: boolean;
  cache: boolean;
  storage_range_test: boolean;
  status: string;
};

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) {
    throw new ApiError(response.status, `request failed: ${response.status}`);
  }
  return (await response.json()) as T;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const api = {
  health: (signal?: AbortSignal) => getJson<HealthResponse>("/health", signal),
  version: (signal?: AbortSignal) => getJson<VersionResponse>("/version", signal),
  ready: (signal?: AbortSignal) => getJson<ReadinessResponse>("/ready", signal),
};
