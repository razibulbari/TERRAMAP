/**
 * API client. Every call uses the real backend; there is no mock data path.
 * Errors are problem+json and are surfaced as ApiError with a stable code.
 */

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Problem = {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  code?: string;
};

/**
 * Double-submit CSRF token. It comes from a cookie the server sets at login and
 * is echoed in a header, which a cross-site form cannot do.
 */
function csrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie
    .split("; ")
    .find((part) => part.startsWith("terramap_csrf="));
  return match ? decodeURIComponent(match.slice("terramap_csrf=".length)) : null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const token = method === "GET" ? null : csrfToken();
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      credentials: "include",
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { "X-CSRF-Token": token } : {}),
      },
      ...init,
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "The API is not reachable.");
  }

  if (response.status === 204) {
    return undefined as T;
  }

  if (!response.ok) {
    let problem: Problem = {};
    try {
      problem = (await response.json()) as Problem;
    } catch {
      problem = {};
    }
    throw new ApiError(
      response.status,
      problem.code ?? "UNKNOWN_ERROR",
      problem.detail ?? problem.title ?? `Request failed with status ${response.status}.`,
    );
  }

  return (await response.json()) as T;
}

export type Actor = { id: string; email: string; roles: string[]; is_service: boolean };
export type Session = { actor: Actor; expires_at: string };

export type Health = { status: string };
export type Readiness = {
  db: boolean;
  storage: boolean;
  cache: boolean;
  storage_range_test: boolean;
  status: string;
};
export type VersionInfo = { app: string; environment: string; api: string };

export type Region = {
  id: string;
  parent_id: string | null;
  level: string;
  code: string | null;
  name: string;
  name_local: string | null;
  boundary_status: string;
  analysis_srid: number | null;
  crs: string | null;
  bbox: number[] | null;
  path: string | null;
  is_current: boolean;
};

export type RegionList = {
  items: Region[];
  next_cursor: string | null;
  total_estimate: number | null;
};

export type RegionHierarchy = {
  region: Region;
  ancestors: Region[];
  children: Region[];
};

export type Publisher = { name: string; acronym: string | null; url: string | null };
export type License = {
  code: string;
  name: string;
  url: string | null;
  attribution_required: boolean;
  review_status: string;
};

export type DatasetSummary = {
  slug: string;
  title: string;
  domain: string;
  legacy_code: string | null;
  publisher: Publisher | null;
  license: License | null;
  current_version: string | null;
  access_route: string | null;
  updated_at: string;
};

export type DatasetVersion = {
  label: string;
  status: string;
  observation_start: string | null;
  observation_end: string | null;
  observation_precision: string;
  publication_date: string | null;
  publication_precision: string;
  crs: string | null;
  axis_order: string;
  vertical_datum: string;
  resolution_text: string | null;
  native_resolution_m: number | null;
  access_route: string;
  delta_terrain_caution: boolean;
  quality_summary: Record<string, unknown> | null;
};

export type DatasetDetail = DatasetSummary & {
  description: string | null;
  status: string;
  versions: DatasetVersion[];
  regions: string[];
};

export type DatasetList = {
  items: DatasetSummary[];
  next_cursor: string | null;
  total_estimate: number | null;
};

export type MapSourceType = "geojson" | "pmtiles" | "mvt" | "cog";

export type MapLayer = {
  slug: string;
  title: string;
  kind: string;
  geometry_type: string | null;
  status: string;
  display_order: number;
  synthetic: boolean;
  dataset: {
    slug: string;
    title: string;
    licence: { code: string; name: string; attribution_required: boolean } | null;
  };
  version: { label: string; status: string; crs: string | null } | null;
  tile: {
    mode: string;
    format: string | null;
    cache_policy: string;
    min_zoom: number;
    max_zoom: number;
  };
  source: { type: MapSourceType; url: string | null };
  renderable: boolean;
  unavailable_reason: string | null;
  extent: number[] | null;
  extent_source: string | null;
  legend: { kind?: string; entries?: { label: string; color: string }[] } | null;
  attribution: string | null;
};

export type CuratorPermission = {
  action: string;
  allowed: boolean;
  condition_text: string | null;
  decided_at: string | null;
};

export type CuratorLicence = {
  code: string;
  name: string;
  url: string | null;
  review_status: string;
  attribution_required: boolean;
  share_alike: boolean;
  reviewed_at: string | null;
  permissions: CuratorPermission[];
  datasets: number;
};

export type CuratorVersion = {
  label: string;
  status: string;
  access_route: string;
  crs: string | null;
  vertical_datum: string;
  resolution_text: string | null;
  publication_date: string | null;
  observation_start: string | null;
};

export type CuratorDataset = {
  slug: string;
  title: string;
  domain: string;
  legacy_code: string | null;
  dataset_status: string;
  licence_code: string | null;
  licence_review_status: string | null;
  versions: CuratorVersion[];
};

export type ValidationFinding = {
  rule_code: string;
  severity: string;
  passed: boolean;
  message: string;
};

export type ValidationResult = {
  dataset: string;
  version: string;
  status: string;
  passed: boolean;
  blocking_failures: number;
  findings: ValidationFinding[];
};

export type PublishResult = {
  dataset: string;
  version: string;
  status: string;
  publication_date: string | null;
  visible_to: Record<string, boolean>;
  note: string;
};

export const api = {
  health: () => request<Health>("/health"),
  ready: () => request<Readiness>("/ready"),
  version: () => request<VersionInfo>("/version"),

  me: () => request<Actor>("/auth/me"),
  login: (email: string, password: string) =>
    request<Session>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),

  regions: (params: Record<string, string | number | undefined>) =>
    request<RegionList>(`/regions?${toQuery(params)}`),
  region: (id: string) => request<Region>(`/regions/${id}`),
  regionHierarchy: (id: string) => request<RegionHierarchy>(`/regions/${id}/hierarchy`),

  datasets: (params: Record<string, string | number | undefined>) =>
    request<DatasetList>(`/datasets?${toQuery(params)}`),
  dataset: (slug: string) => request<DatasetDetail>(`/datasets/${slug}`),

  layers: () => request<MapLayer[]>("/layers"),

  curatorLicences: () => request<CuratorLicence[]>("/curation/licences"),
  reviewLicence: (code: string, reviewStatus: string, note: string) =>
    request<CuratorLicence>(`/curation/licences/${code}/review`, {
      method: "POST",
      body: JSON.stringify({ review_status: reviewStatus, note }),
    }),
  decideLicencePermission: (
    code: string,
    action: string,
    allowed: boolean,
    conditionText: string | null,
  ) =>
    request<CuratorLicence>(`/curation/licences/${code}/permissions/${action}`, {
      method: "PUT",
      body: JSON.stringify({ allowed, condition_text: conditionText }),
    }),
  curatorDatasets: () => request<CuratorDataset[]>("/curation/datasets"),
  validateVersion: (slug: string, label: string) =>
    request<ValidationResult>(`/curation/datasets/${slug}/versions/${label}/validate`, {
      method: "POST",
    }),
  publishVersion: (slug: string, label: string) =>
    request<PublishResult>(`/curation/datasets/${slug}/versions/${label}/publish`, {
      method: "POST",
    }),
};

function toQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.toString();
}
