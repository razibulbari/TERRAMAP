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

export type BinaryDownload = {
  blob: Blob;
  filename: string;
  sha256: string | null;
  attribution: string | null;
};

async function requestBinary(path: string, init?: RequestInit): Promise<BinaryDownload> {
  const method = (init?.method ?? "GET").toUpperCase();
  const token = method === "GET" ? null : csrfToken();
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      credentials: "include",
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { "X-CSRF-Token": token } : {}),
      },
      ...init,
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "The API is not reachable.");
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
  const disposition = response.headers.get("content-disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  return {
    blob: await response.blob(),
    filename: match?.[1] ?? "terramap-export",
    sha256: response.headers.get("x-terramap-export-sha256"),
    attribution: response.headers.get("x-terramap-attribution"),
  };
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

export type AttributionSource = {
  source_title: string | null;
  publisher: string | null;
  licence_code: string | null;
  licence_name: string | null;
  licence_url: string | null;
  source_url: string | null;
  snapshot_date: string | null;
  required_text: string | null;
  modification_notice: string | null;
};

export type AttributionInfo = {
  required: boolean;
  text: string;
  source_title: string | null;
  publisher: string | null;
  licence_code: string | null;
  licence_name: string | null;
  licence_url: string | null;
  source_url: string | null;
  snapshot_date: string | null;
  modification_notice: string | null;
  share_alike: boolean;
  synthetic: boolean;
  sources: AttributionSource[];
};

export type DatasetAvailability = {
  viewable: boolean;
  public: boolean;
  analyzable: boolean;
  downloadable: boolean;
  redistributable: boolean;
  download_reason: string | null;
  note: string | null;
};

export type AssetSummary = {
  id: string;
  role: string;
  filename: string;
  format: string;
  size_bytes: number;
  sha256: string;
  crs: string | null;
  tile_id: string | null;
  qualification_status: string;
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
  availability?: DatasetAvailability | null;
  attribution?: AttributionInfo | null;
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
  source_url?: string | null;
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

export type MapSourceType = "geojson" | "pmtiles" | "mvt" | "cog" | "xyz";

export type RasterCategory = {
  value: number;
  color: string;
  label?: string | null;
};

export type RasterRenderConfig = {
  mode: "grayscale" | "ramp" | "categorical" | "rgb";
  band?: number;
  bands?: number[] | null;
  ramp?: string;
  categories?: RasterCategory[] | null;
  display_min?: number | null;
  display_max?: number | null;
  resampling?: "nearest" | "bilinear";
};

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
  version: {
    label: string;
    status: string;
    crs: string | null;
    observation_start?: string | null;
    observation_end?: string | null;
    publication_date?: string | null;
    resolution_text?: string | null;
  } | null;
  tile: {
    mode: string;
    format: string | null;
    cache_policy: string;
    min_zoom: number;
    max_zoom: number;
  };
  source: { type: MapSourceType; url: string | null; layer?: string | null };
  renderable: boolean;
  unavailable_reason: string | null;
  extent: number[] | null;
  extent_source: string | null;
  legend: {
    kind?: string;
    entries?: { label: string; color: string; value?: number }[];
  } | null;
  attribution: string | null;
  attribution_info?: AttributionInfo | null;
  origin?: "source" | "derived" | null;
  operation?: string | null;
  feature_count?: number | null;
  validation_status?: string | null;
  asset_format?: string | null;
  asset_sha256?: string | null;
  raster?: {
    width: number;
    height: number;
    bands: number;
    dtype: string;
    nodata: number | null;
    crs: string;
    origin: number[];
    pixel_size: number[];
    resolution_x: number;
    resolution_y: number;
    source_role: string;
    derived: {
      operation: string | null;
      operation_version: string | null;
      job_id: string | null;
      validation_passed: boolean;
    } | null;
  } | null;
  render?: {
    config: RasterRenderConfig;
    config_version: number;
    key: string;
    modes: string[];
    ramps: string[];
    resampling: string[];
  } | null;
};

export type LayerFeatureItem = {
  feature_ref: string;
  properties: Record<string, unknown>;
  authoritative: boolean;
};

export type LayerFeatureList = {
  layer: string;
  title: string;
  crs: string;
  delivery: MapSourceType;
  feature_count: number | null;
  count: number;
  truncated: boolean;
  items: LayerFeatureItem[];
};

export type LayerFeature = {
  layer: string;
  feature_ref: string;
  properties: Record<string, unknown>;
  geometry: { type: string; coordinates: unknown } | null;
  geometry_type: string | null;
  crs: string;
  authoritative: boolean;
  origin: "staged" | "derived_artifact";
  note: string;
};

export type MapLayerData = {
  layer: string;
  synthetic: boolean;
  crs: string;
  note: string;
  data: { type: string; features: unknown[] };
  feature_count: number;
  truncated: boolean;
  origin: "source" | "derived" | null;
  operation: string | null;
  validation: Record<string, unknown> | null;
};

export type CuratorPermission = {
  action: string;
  allowed: boolean;
  condition_text: string | null;
  decision_state?: string;
  evidence_reference?: string | null;
  decided_at: string | null;
};

export type LicenceEvidence = {
  id: string;
  topic: string;
  title: string;
  source_url: string;
  accessed_on: string;
  finding: string;
  supports: string[];
  created_at: string;
};

export type CuratorLicence = {
  code: string;
  name: string;
  url: string | null;
  review_status: string;
  attribution_required: boolean;
  share_alike: boolean;
  reviewed_at: string | null;
  review_note?: string | null;
  review_evidence_reference?: string | null;
  permissions: CuratorPermission[];
  evidence?: LicenceEvidence[];
  datasets: number;
};

export type CuratorVersion = {
  id: string;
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

export type PilotTechnicalCheck = {
  name: string;
  passed: boolean;
  detail?: unknown;
};

export type PilotCandidate = {
  id: string;
  source_id: string;
  provider: string;
  dataset_slug: string;
  version_label: string;
  licence_code: string;
  expected_sha256: string;
  file_size_bytes: number;
  source_url: string;
  observation_start: string | null;
  observation_end: string | null;
  observation_precision: string;
  bbox: number[];
  allowed_actions: string[];
  qualification_evidence: string | null;
  evidence: {
    artifact?: Record<string, unknown>;
    source?: Record<string, unknown>;
    technical_checks?: PilotTechnicalCheck[];
    [key: string]: unknown;
  };
  technical_status: string;
  technical_checked_at: string | null;
  admission_id: string | null;
  admission_status: string | null;
  created_by: string | null;
  created_at: string;
};

export type PilotReadinessStage = {
  name: string;
  label: string;
  status: "complete" | "blocked" | "pending" | "not_started";
  detail: string;
};

export type PilotReadiness = {
  candidate_id: string;
  dataset_slug: string;
  version_label: string;
  technical_status: string;
  admission_status: string | null;
  stages: PilotReadinessStage[];
  blockers: string[];
  ready_for_approval: boolean;
  ready_for_ingestion: boolean;
  ready_for_publication: boolean;
};

export type PilotAdmission = {
  id: string;
  candidate_id: string | null;
  source_id: string;
  provider: string;
  dataset_slug: string;
  version_label: string;
  licence_code: string;
  expected_sha256: string;
  file_size_bytes: number;
  source_url: string;
  bbox: number[];
  allowed_actions: string[];
  status: string;
  requested_by: string | null;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  qualification_evidence: string | null;
  created_at: string;
};

export type LayerCreateResult = {
  slug: string;
  title: string;
  dataset: string;
  version: string;
  status: string;
  kind: string;
  tile_mode: string;
  tile_format: string;
  asset_id: string;
  asset_sha256: string;
  source_layer: string;
  geometry_type: string | null;
  staged: boolean;
  legend: Record<string, unknown>;
  note: string;
};

export type ProcessingOperation = {
  name: string;
  version: string;
  title: string;
  description: string;
  output: { kind: "result" | "raster"; dtype: string | null; bands: number | null };
  parameters: Record<string, string>;
  crs: string;
  nodata: string;
  memory: string;
  precision: string;
  failures: string[];
};

export type ProcessingDerived = {
  id: string;
  operation: string;
  operation_version: string;
  format: string;
  sha256: string;
  size_bytes: number;
  width?: number | null;
  height?: number | null;
  bands?: number | null;
  dtype?: string | null;
  feature_count?: number | null;
  geometry_types?: Record<string, number> | null;
  crs: string;
  nodata: number | null;
  backend: string;
  validation_passed: boolean;
  status: string;
  unpublished: boolean;
  created_at: string;
};

export type ProcessingJob = {
  id: string;
  status: "queued" | "running" | "cancelling" | "succeeded" | "failed" | "cancelled";
  operation: string | null;
  asset_id: string | null;
  parameters: Record<string, unknown>;
  backend: string;
  progress: number;
  attempts: number;
  max_attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested_at: string | null;
  error: { code: string | null; detail: string | null } | null;
  result: Record<string, unknown> | null;
  derived: ProcessingDerived | null;
  can_cancel: boolean;
};

export type ProcessingJobList = { items: ProcessingJob[]; count: number };

export type ProcessingJobCreate = {
  asset_id: string;
  operation: string;
  parameters: Record<string, unknown>;
  backend?: "numpy" | "rust";
  idempotency_key?: string;
};

export type VectorOperation = {
  name: string;
  version: string;
  title?: string;
  description?: string;
  output_kind?: "features" | "result";
  parameters?: Record<string, string>;
};

export type VectorSource = {
  id: string;
  asset_id: string;
  layer: string | null;
  format: string;
  crs: string;
  crs_srid: number;
  feature_count: number;
  geometry_types: Record<string, number>;
  attribute_schema: { name: string; types: string[] }[];
  dimensions: Record<string, unknown>;
  source_sha256: string;
  spatial_index: boolean;
  created_at: string;
  validation?: Record<string, unknown> | null;
};

export type VectorJob = ProcessingJob & { source_id: string | null };
export type VectorJobList = { items: VectorJob[]; count: number };

export type VectorJobCreate = {
  source_id: string;
  operation: string;
  parameters?: Record<string, unknown>;
  overlay_crs?: string | null;
  idempotency_key?: string;
};

export type VersionAsset = {
  asset_id: string;
  role: string;
  filename: string;
  format: string;
  size_bytes: number;
  sha256: string;
  crs: string | null;
  band_count: number | null;
  tile_id?: string | null;
  qualification_status?: string;
  source_reference?: string | null;
  extent?: number[] | null;
  derived: {
    product_id: string;
    job_id: string;
    operation: string;
    operation_version: string;
    parameters: Record<string, unknown>;
    backend: string;
    software_versions: Record<string, unknown>;
    source_asset_id: string;
    source: Record<string, unknown>;
    source_checksum: string | null;
    output_checksum: string;
    crs: string;
    nodata: number | null;
    created_at: string;
    validation_passed: boolean;
    adopted_at: string | null;
    job_status: string | null;
  } | null;
};

export type VersionFinding = {
  rule_code: string;
  severity: string;
  passed: boolean;
  message: string;
  asset_id: string | null;
  detail: Record<string, unknown> | null;
};

export type VersionValidation = {
  run_id: string | null;
  created_at: string | null;
  verdict: string;
  blocking_failures: number;
  warning_failures: number;
  findings: VersionFinding[];
};

export type VersionAdoption = {
  adoption_id: string;
  product_id: string;
  asset_id: string;
  adopted_at: string;
  adopted_by: string | null;
  note: string | null;
  operation: string | null;
  operation_version: string | null;
  job_id: string | null;
  source_asset_id: string | null;
  source_version: string | null;
  backend: string | null;
  sha256: string;
  validation_passed: boolean;
};

export type VersionDetail = {
  id: string;
  dataset: string;
  dataset_title: string;
  label: string;
  status: string;
  access_route: string;
  crs: string | null;
  vertical_datum: string;
  resolution_text: string | null;
  observation_start: string | null;
  observation_end: string | null;
  publication_date: string | null;
  created_at: string;
  updated_at: string;
  assets: VersionAsset[];
  adoptions: VersionAdoption[];
  validation: VersionValidation | null;
  validation_history: { run_id: string; created_at: string | null; blocking_failures: number }[];
  readiness: { check: string; passed: boolean; detail: string }[];
  publish_ready: boolean;
  completeness?: Record<string, unknown>;
  lifecycle?: Record<string, unknown>;
  asset_manifest?: Record<string, unknown> | null;
  history: { id: string; label: string; status: string; created_at: string; published: boolean; supersedes: string | null }[];
  note: string;
};

export type AdoptResult = {
  adopted: boolean;
  already_adopted: boolean;
  version_id: string;
  version_label: string;
  asset: VersionAsset;
  adoption: VersionAdoption;
  verdict: string;
};

export type TemporalAsset = {
  asset_id: string;
  role: string;
  format: string;
  filename: string;
  sha256: string;
  crs: string | null;
  band_count: number | null;
  width: number | null;
  height: number | null;
  dtype: string | null;
  nodata: number | null;
  origin: number[] | null;
  pixel_size: number[] | null;
};

export type TemporalLayer = {
  slug: string;
  title: string;
  renderable: boolean;
  source_type: string;
  kind: string;
};

export type TemporalObservation = {
  version_id: string;
  version_label: string;
  status: string;
  observation_start: string | null;
  observation_end: string | null;
  observation_precision: string;
  temporal_kind: string;
  publication_date: string | null;
  publication_precision: string;
  acquired_at: string | null;
  ingested_at: string | null;
  processed_at: string | null;
  revised_at: string | null;
  created_at: string;
  updated_at: string;
  supersedes: string | null;
  crs: string | null;
  assets: TemporalAsset[];
  layers: TemporalLayer[];
  quality_summary: Record<string, unknown> | null;
};

export type TemporalDatasetSummary = {
  slug: string;
  title: string;
  domain: string;
  synthetic: boolean;
  licence: {
    code: string;
    name: string;
    attribution_required: boolean;
    share_alike: boolean;
  } | null;
  publisher: string | null;
  temporal: boolean;
  observation_count: number;
  matched_observation_count: number;
  first_observation: string | null;
  last_observation: string | null;
  period_labels: string[];
  attribution: string | null;
};

export type TemporalGap = {
  after: string;
  before: string;
  days: number;
  missing_years: number[];
  missing_months: string[];
  note: string;
};

export type TemporalDatasetDetail = TemporalDatasetSummary & {
  description: string | null;
  observations: TemporalObservation[];
  coverage: {
    observation_count: number;
    unknown_date_count: number;
    first_observation: string | null;
    last_observation: string | null;
    precisions: string[];
    complete_span_without_gaps: boolean;
    caveat: string;
  };
  gaps: TemporalGap[];
  note: string;
};

export type TemporalJob = {
  id: string;
  status: "queued" | "running" | "cancelling" | "succeeded" | "failed" | "cancelled";
  operation: string | null;
  asset_id: string | null;
  parameters: Record<string, unknown>;
  inputs: Record<string, unknown>[];
  backend: string;
  progress: number;
  attempts: number;
  max_attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested_at: string | null;
  error: { code: string | null; detail: string | null } | null;
  result: Record<string, unknown> | null;
  derived: {
    id: string;
    kind: string;
    format: string;
    sha256: string;
    size_bytes: number;
    validation_passed: boolean;
    unpublished: boolean;
  } | null;
  can_cancel: boolean;
};

export type TemporalJobList = { items: TemporalJob[]; count: number };

export type TemporalJobCreate = {
  operation: "continuous_difference" | "categorical_transition" | "land_cover_transition" | "temporal_statistics";
  inputs: { version_id: string; asset_id?: string | null; band?: number }[];
  parameters: Record<string, unknown>;
  idempotency_key?: string;
};

export type TemporalResultPayload = {
  job_id: string;
  operation: string;
  result: Record<string, unknown>;
  derived: TemporalJob["derived"];
  result_sha256: string;
  result_size_bytes: number;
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
  assets: (slug: string, label: string) =>
    request<AssetSummary[]>(`/datasets/${slug}/versions/${label}/assets`),
  assetDownloadUrl: (assetId: string, format: "original" | "geojson" | "csv" = "original") =>
    `${BASE}/assets/${assetId}/download?format=${format}`,
  exportMap: (payload: { title: string; layers: string[]; bbox: number[] }) =>
    requestBinary("/map-exports/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  layers: () => request<MapLayer[]>("/layers"),
  layerData: (slug: string) => request<MapLayerData>(`/layers/${slug}/data`),
  layerFeatures: (slug: string, bbox: number[] | null, limit = 50) =>
    request<LayerFeatureList>(
      `/layers/${slug}/features?${toQuery({
        bbox: bbox ? bbox.map((value) => value.toFixed(6)).join(",") : undefined,
        limit,
      })}`,
    ),
  layerFeature: (slug: string, featureRef: string) =>
    request<LayerFeature>(`/layers/${slug}/features/${encodeURIComponent(featureRef)}`),
  updateRasterRender: (slug: string, config: RasterRenderConfig) =>
    request<MapLayer>(`/layers/${slug}/render`, {
      method: "PUT",
      body: JSON.stringify({ config }),
    }),

  temporalDatasets: (params: Record<string, string | number | undefined> = {}) =>
    request<TemporalDatasetSummary[]>(`/temporal/datasets?${toQuery(params)}`),
  temporalDataset: (slug: string) => request<TemporalDatasetDetail>(`/temporal/datasets/${slug}`),
  temporalJobs: (status?: string) =>
    request<TemporalJobList>(`/temporal/jobs?${toQuery({ status })}`),
  temporalJob: (id: string) => request<TemporalJob>(`/temporal/jobs/${id}`),
  createTemporalJob: (payload: TemporalJobCreate) =>
    request<TemporalJob>("/temporal/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelTemporalJob: (id: string) =>
    request<TemporalJob>(`/temporal/jobs/${id}/cancel`, { method: "POST" }),
  temporalResult: (id: string) => request<TemporalResultPayload>(`/temporal/jobs/${id}/result`),

  processingOperations: () => request<ProcessingOperation[]>("/processing/operations"),
  processingJobs: (status?: string) =>
    request<ProcessingJobList>(`/processing/jobs?${toQuery({ status })}`),
  processingJob: (id: string) => request<ProcessingJob>(`/processing/jobs/${id}`),
  createProcessingJob: (payload: ProcessingJobCreate) =>
    request<ProcessingJob>("/processing/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelProcessingJob: (id: string) =>
    request<ProcessingJob>(`/processing/jobs/${id}/cancel`, { method: "POST" }),

  vectorOperations: () => request<VectorOperation[]>("/vector/operations"),
  vectorSources: (limit = 50) =>
    request<{ items: VectorSource[]; count: number }>(`/vector/sources?limit=${limit}`),
  vectorSource: (id: string) => request<VectorSource>(`/vector/sources/${id}`),
  stageVectorSource: (payload: { asset_id: string; layer?: string | null }) =>
    request<VectorSource>("/vector/sources", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  vectorJobs: (status?: string, limit = 50) =>
    request<VectorJobList>(`/vector/jobs?${toQuery({ status, limit })}`),
  vectorJob: (id: string) => request<VectorJob>(`/vector/jobs/${id}`),
  createVectorJob: (payload: VectorJobCreate) =>
    request<VectorJob>("/vector/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelVectorJob: (id: string) =>
    request<VectorJob>(`/vector/jobs/${id}/cancel`, { method: "POST" }),
  validateVectorSource: (sourceId: string) =>
    request<Record<string, unknown>>("/vector/validation", {
      method: "POST",
      body: JSON.stringify({ source_id: sourceId }),
    }),

  curatorLicences: () => request<CuratorLicence[]>("/curation/licences"),
  reviewLicence: (
    code: string,
    reviewStatus: string,
    note: string,
    evidenceReference: string | null = null,
  ) =>
    request<CuratorLicence>(`/curation/licences/${code}/review`, {
      method: "POST",
      body: JSON.stringify({
        review_status: reviewStatus,
        note,
        evidence_reference: evidenceReference,
      }),
    }),
  decideLicencePermission: (
    code: string,
    action: string,
    allowed: boolean,
    conditionText: string | null,
    evidenceReference: string | null = null,
  ) =>
    request<CuratorLicence>(`/curation/licences/${code}/permissions/${action}`, {
      method: "PUT",
      body: JSON.stringify({
        allowed,
        condition_text: conditionText,
        evidence_reference: evidenceReference,
      }),
    }),
  recordLicenceEvidence: (
    code: string,
    payload: {
      topic: string;
      title: string;
      source_url: string;
      accessed_on: string;
      finding: string;
      supports: string[];
    },
  ) =>
    request<CuratorLicence>(`/curation/licences/${code}/evidence`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  curatorDatasets: () => request<CuratorDataset[]>("/curation/datasets"),
  createVersion: (
    slug: string,
    payload: {
      label: string;
      crs?: string | null;
      access_route?: string;
      vertical_datum?: string;
      resolution_text?: string | null;
      supersedes?: string | null;
    },
  ) =>
    request<VersionDetail>(`/curation/datasets/${slug}/versions`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  versionDetail: (id: string) => request<VersionDetail>(`/versions/${id}`),
  adoptProduct: (versionId: string, productId: string, note: string | null) =>
    request<AdoptResult>(`/versions/${versionId}/assets/adopt`, {
      method: "POST",
      body: JSON.stringify({ product_id: productId, note }),
    }),
  validateVersionById: (id: string) =>
    request<ValidationResult>(`/versions/${id}/validate`, { method: "POST" }),
  versionValidation: (id: string) =>
    request<{ version_id: string; validation: VersionValidation | null }>(
      `/versions/${id}/validation`,
    ),
  validateVersion: (slug: string, label: string) =>
    request<ValidationResult>(`/curation/datasets/${slug}/versions/${label}/validate`, {
      method: "POST",
    }),
  publishVersion: (slug: string, label: string) =>
    request<PublishResult>(`/curation/datasets/${slug}/versions/${label}/publish`, {
      method: "POST",
    }),
  createVersionLayer: (slug: string, label: string, title?: string) =>
    request<LayerCreateResult>(`/curation/datasets/${slug}/versions/${label}/layers`, {
      method: "POST",
      body: JSON.stringify({ title: title ?? null, display_order: 0, legend: [] }),
    }),
  pilotCandidates: () => request<PilotCandidate[]>("/temporal/pilot-candidates"),
  registerPilotCandidate: (payload: Record<string, unknown>) =>
    request<PilotCandidate>("/temporal/pilot-candidates", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  pilotReadiness: (candidateId: string) =>
    request<PilotReadiness>(`/temporal/pilot-candidates/${candidateId}/readiness`),
  requestPilotAdmission: (candidateId: string) =>
    request<PilotAdmission>(`/temporal/pilot-candidates/${candidateId}/request-admission`, {
      method: "POST",
    }),
  pilotAdmissions: () => request<PilotAdmission[]>("/temporal/pilot-admissions"),
  decidePilotAdmission: (admissionId: string, decision: "approved" | "rejected" | "revoked", note: string) =>
    request<PilotAdmission>(`/temporal/pilot-admissions/${admissionId}/decision`, {
      method: "POST",
      body: JSON.stringify({ decision, note }),
    }),
};

function toQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.toString();
}
