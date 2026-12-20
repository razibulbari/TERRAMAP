import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  MapLayer,
  RasterRenderConfig,
  TemporalDatasetDetail,
  TemporalDatasetSummary,
  TemporalJob,
} from "../../lib/api";
import { TemporalPanel } from "./TemporalPanel";

const SUMMARY: TemporalDatasetSummary = {
  slug: "syn-temporal-series",
  title: "SYNTHETIC multi-year series",
  domain: "synthetic",
  synthetic: true,
  licence: {
    code: "SYNTH-DEV-1.0",
    name: "Synthetic fixture licence",
    attribution_required: true,
    share_alike: false,
  },
  publisher: "TERRAMAP synthetic fixtures",
  temporal: true,
  observation_count: 3,
  matched_observation_count: 3,
  first_observation: "2021-01-01",
  last_observation: "2024-12-31",
  period_labels: ["2021", "2023", "2024"],
  attribution: "TERRAMAP synthetic fixtures — Synthetic fixture licence (SYNTH-DEV-1.0)",
};

function observation(year: number, versionId: string, layerSlug: string) {
  return {
    version_id: versionId,
    version_label: `v${year}`,
    status: "published",
    observation_start: `${year}-01-01`,
    observation_end: `${year}-12-31`,
    observation_precision: "year",
    temporal_kind: "period",
    publication_date: `${year + 1}-02-01`,
    publication_precision: "day",
    acquired_at: null,
    ingested_at: null,
    processed_at: null,
    revised_at: null,
    created_at: `${year + 1}-01-01T00:00:00Z`,
    updated_at: `${year + 1}-01-01T00:00:00Z`,
    supersedes: null,
    crs: "EPSG:32634",
    assets: [
      {
        asset_id: `asset-${year}`,
        role: "raw",
        format: "GEOTIFF",
        filename: `land-${year}.tif`,
        sha256: `${year}`.padEnd(64, "a"),
        crs: "EPSG:32634",
        band_count: 1,
        width: 64,
        height: 64,
        dtype: "uint8",
        nodata: 255,
        origin: [431000, 6653000],
        pixel_size: [30, -30],
      },
    ],
    layers: [
      {
        slug: layerSlug,
        title: `SYNTHETIC land cover ${year}`,
        renderable: true,
        source_type: "xyz",
        kind: "raster",
      },
    ],
    quality_summary: null,
  };
}

const DETAIL: TemporalDatasetDetail = {
  ...SUMMARY,
  description: "Synthetic multi-year land cover",
  observations: [
    observation(2021, "ver-2021", "syn-land-2021"),
    observation(2023, "ver-2023", "syn-land-2023"),
    observation(2024, "ver-2024", "syn-land-2024"),
  ],
  coverage: {
    observation_count: 3,
    unknown_date_count: 0,
    first_observation: "2021-01-01",
    last_observation: "2024-12-31",
    precisions: ["year"],
    complete_span_without_gaps: false,
    caveat: "Gap means no recorded observation.",
  },
  gaps: [
    {
      after: "2021-12-31",
      before: "2023-01-01",
      days: 366,
      missing_years: [2022],
      missing_months: [],
      note: "Missing periods are not interpolated and no synthetic observation is created.",
    },
  ],
  note: "No latest version substitution.",
};

function layer(slug: string, title: string, renderKey: string, config: RasterRenderConfig): MapLayer {
  return {
    slug,
    title,
    kind: "raster",
    geometry_type: null,
    status: "published",
    display_order: 10,
    synthetic: true,
    dataset: { slug: SUMMARY.slug, title: SUMMARY.title, licence: SUMMARY.licence },
    version: { label: "v", status: "published", crs: "EPSG:32634" },
    tile: { mode: "on_demand", format: "png", cache_policy: "private_no_store", min_zoom: 0, max_zoom: 20 },
    source: { type: "xyz", url: `/api/v1/layers/${slug}/tiles/{z}/{x}/{y}.png?v=${renderKey}` },
    renderable: true,
    unavailable_reason: null,
    extent: null,
    extent_source: null,
    legend: { kind: "categories", entries: [] },
    attribution: SUMMARY.attribution,
    origin: "source",
    asset_format: "GEOTIFF",
    asset_sha256: "a".repeat(64),
    raster: {
      width: 64,
      height: 64,
      bands: 1,
      dtype: "uint8",
      nodata: 255,
      crs: "EPSG:32634",
      origin: [431000, 6653000],
      pixel_size: [30, -30],
      resolution_x: 30,
      resolution_y: 30,
      source_role: "source",
      derived: null,
    },
    render: {
      config,
      config_version: 1,
      key: renderKey,
      modes: ["categorical", "grayscale"],
      ramps: ["greys"],
      resampling: ["nearest"],
    },
  };
}

const SHARED_CONFIG = {
  mode: "categorical" as const,
  band: 0,
  categories: [
    { value: 1, color: "#4fb3a0", label: "Water" },
    { value: 2, color: "#6aa8d8", label: "Vegetation" },
  ],
  resampling: "nearest" as const,
};

const LAYERS: MapLayer[] = [
  layer("syn-land-2021", "SYNTHETIC land cover 2021", "key-2021", SHARED_CONFIG),
  layer("syn-land-2023", "SYNTHETIC land cover 2023", "key-2023", SHARED_CONFIG),
  layer("syn-land-2024", "SYNTHETIC land cover 2024", "key-2024", SHARED_CONFIG),
];

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockApi(overrides: { detail?: TemporalDatasetDetail; job?: TemporalJob; layers?: MapLayer[] } = {}) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const path = url.split("?")[0] ?? url;
      calls.push({ url, init });
      if (path.endsWith("/temporal/datasets")) return Promise.resolve(jsonResponse([SUMMARY]));
      if (path.endsWith(`/temporal/datasets/${SUMMARY.slug}`)) {
        return Promise.resolve(jsonResponse(overrides.detail ?? DETAIL));
      }
      if (path.endsWith("/temporal/jobs") && init?.method === "POST") {
        return Promise.resolve(jsonResponse(overrides.job ?? JOB_SUCCEEDED, 201));
      }
      if (path.includes("/layers/") && path.endsWith("/render") && init?.method === "PUT") {
        return Promise.resolve(jsonResponse(LAYERS[1]));
      }
      return Promise.resolve(jsonResponse({ detail: "not mocked" }, 404));
    }),
  );
  return calls;
}

const JOB_SUCCEEDED: TemporalJob = {
  id: "job-1",
  status: "succeeded",
  operation: "land_cover_transition",
  asset_id: "asset-2021",
  parameters: {},
  inputs: [],
  backend: "numpy",
  progress: 100,
  attempts: 1,
  max_attempts: 2,
  created_at: "2026-01-01T00:00:00Z",
  started_at: "2026-01-01T00:00:01Z",
  finished_at: "2026-01-01T00:00:02Z",
  cancel_requested_at: null,
  error: null,
  derived: {
    id: "product-1",
    kind: "temporal_table",
    format: "JSON",
    sha256: "f".repeat(64),
    size_bytes: 1024,
    validation_passed: true,
    unpublished: true,
  },
  can_cancel: false,
  result: {
    operation: "land_cover_transition",
    operation_version: "temporal-024.1.0",
    crs: "EPSG:32634",
    alignment: { decision: "native_grid_identical", resampling: "none" },
    nodata_policy: "a pixel is excluded when either input is NoData/NaN",
    area_method: "projected_crs_pixel_area",
    inputs: [
      { version_label: "v2021", observation_start: "2021-01-01", observation_end: "2021-12-31", sha256: "1".repeat(64) },
      { version_label: "v2023", observation_start: "2023-01-01", observation_end: "2023-12-31", sha256: "2".repeat(64) },
    ],
    valid_pixels: 10,
    changed_pixels: 4,
    unchanged_pixels: 6,
    excluded_pixels: 2,
    summary: {
      valid_area_m2: 1000,
      changed_area_m2: 400,
      classes: [
        {
          code: 1,
          label: "Water",
          area_a_m2: 500,
          area_b_m2: 300,
          persistence_m2: 200,
          gross_gain_m2: 100,
          gross_loss_m2: 300,
          net_change_m2: -200,
        },
      ],
    },
    matrix: {
      row_codes: [1, 2],
      column_codes: [1, 2],
      row_labels: ["Water", "Vegetation"],
      column_labels: ["Water", "Vegetation"],
      counts: [
        [2, 4],
        [1, 3],
      ],
    },
    reconciliation: { checks: { area_balance: true } },
  },
};

const noop = () => undefined;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("temporal panel", () => {
  it("shows observation timeline, versions, missing periods and synthetic labelling", async () => {
    mockApi();
    render(
      <TemporalPanel
        layers={LAYERS}
        canCreateJobs
        canEditRender
        onActivateObservation={noop}
        onLayerUpdated={noop}
      />,
    );

    expect(await screen.findByRole("button", { name: /Show observation 2021-01-01 to 2021-12-31 version v2021/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Show observation 2023-01-01 to 2023-12-31 version v2023/ })).toBeInTheDocument();
    expect(screen.getByText(/Synthetic fixture — not real Khulna observations/)).toBeInTheDocument();
    expect(screen.getAllByText(/Synthetic fixture licence/).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Missing observations")).toHaveTextContent("No observation for 2022");
    expect(screen.queryByRole("button", { name: /Show observation 2022/ })).toBeNull();
    expect(screen.getByText("Selected observation date")).toBeInTheDocument();
    expect(screen.getByText("Publication date")).toBeInTheDocument();
  });

  it("switches the selected observation and activates its layers", async () => {
    mockApi();
    const activate = vi.fn();
    render(
      <TemporalPanel
        layers={LAYERS}
        canCreateJobs
        canEditRender
        onActivateObservation={activate}
        onLayerUpdated={noop}
      />,
    );
    const button = await screen.findByRole("button", {
      name: /Show observation 2021-01-01 to 2021-12-31 version v2021/,
    });
    fireEvent.click(button);
    expect(activate).toHaveBeenCalledWith(SUMMARY.slug, ["syn-land-2021"]);
    expect(button).toHaveAttribute("aria-pressed", "true");
  });

  it("compares two explicit versions, shows shared rendering and switches before/after/both", async () => {
    mockApi();
    const activate = vi.fn();
    render(
      <TemporalPanel
        layers={LAYERS}
        canCreateJobs
        canEditRender
        onActivateObservation={activate}
        onLayerUpdated={noop}
      />,
    );
    await screen.findByRole("button", {
      name: /Show observation 2021-01-01 to 2021-12-31 version v2021/,
    });
    fireEvent.click(screen.getByLabelText("Compare two observation versions"));
    const compareNote = screen.getByText("Comparing A:").closest(".note");
    expect(compareNote).toHaveTextContent("v2023");
    expect(compareNote).toHaveTextContent("with B:");
    expect(compareNote).toHaveTextContent("v2024");
    expect(screen.getByText(/Shared rendering:/)).toHaveTextContent("yes");

    fireEvent.click(screen.getByRole("button", { name: "Show earlier (A)" }));
    expect(activate).toHaveBeenLastCalledWith(SUMMARY.slug, ["syn-land-2023"]);
    fireEvent.click(screen.getByRole("button", { name: "Show later (B)" }));
    expect(activate).toHaveBeenLastCalledWith(SUMMARY.slug, ["syn-land-2024"]);
    fireEvent.click(screen.getByRole("button", { name: "Show both" }));
    expect(activate).toHaveBeenLastCalledWith(SUMMARY.slug, ["syn-land-2023", "syn-land-2024"]);
  });

  it("warns when rendering differs and lets a curator share the earlier display configuration", async () => {
    const otherConfig: RasterRenderConfig = {
      mode: "ramp",
      band: 0,
      ramp: "greys",
      display_min: 0,
      display_max: 255,
      resampling: "nearest",
    };
    const differentLayers = [
      LAYERS[0]!,
      layer("syn-land-2023", "SYNTHETIC land cover 2023", "differentkey", otherConfig),
      LAYERS[2]!,
    ];
    mockApi({ layers: differentLayers });
    const updated = vi.fn();
    render(
      <TemporalPanel
        layers={differentLayers}
        canCreateJobs
        canEditRender
        onActivateObservation={noop}
        onLayerUpdated={updated}
      />,
    );
    await screen.findByText(/Selected observation date/);
    fireEvent.click(screen.getByLabelText("Compare two observation versions"));
    expect(screen.getByText(/Shared rendering:/)).toHaveTextContent("no");
    fireEvent.click(screen.getByRole("button", { name: "Apply A display configuration to B" }));
    await waitFor(() => expect(updated).toHaveBeenCalled());
  });

  it("creates a reproducible change job and displays the transition matrix", async () => {
    const calls = mockApi();
    render(
      <TemporalPanel
        layers={LAYERS}
        canCreateJobs
        canEditRender
        onActivateObservation={noop}
        onLayerUpdated={noop}
      />,
    );
    await screen.findByText(/Selected observation date/);
    fireEvent.click(screen.getByRole("button", { name: "Use class labels from the earlier layer legend" }));
    fireEvent.click(screen.getByRole("button", { name: "Run temporal analysis" }));

    expect(await screen.findByText(/Result: Land-cover transition and area balance/)).toBeInTheDocument();
    const post = calls.find((call) => call.url.endsWith("/temporal/jobs") && call.init?.method === "POST");
    expect(post).toBeTruthy();
    const body = JSON.parse(String(post?.init?.body));
    expect(body.operation).toBe("land_cover_transition");
    expect(body.inputs.map((item: { version_id: string }) => item.version_id)).toEqual(["ver-2023", "ver-2024"]);
    expect(body.parameters.class_schema).toEqual([
      { code: 1, label: "Water" },
      { code: 2, label: "Vegetation" },
    ]);
    expect(screen.getByText(/Class-to-class transition matrix/)).toBeInTheDocument();
    expect(screen.getByText("Water (1)")).toBeInTheDocument();
    expect(screen.getByText(/-200 m²/)).toBeInTheDocument();
    expect(screen.getAllByText(/unpublished draft/).length).toBeGreaterThan(0);
  });

  it("refuses a reversed comparison in the interface before creating a job", async () => {
    const calls = mockApi();
    render(
      <TemporalPanel
        layers={LAYERS}
        canCreateJobs
        canEditRender
        onActivateObservation={noop}
        onLayerUpdated={noop}
      />,
    );
    await screen.findByText(/Selected observation date/);
    fireEvent.change(screen.getByLabelText("Job earlier observation (A)"), { target: { value: "ver-2024" } });
    fireEvent.change(screen.getByLabelText("Job later observation (B)"), { target: { value: "ver-2021" } });
    fireEvent.click(screen.getByRole("button", { name: "Run temporal analysis" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/ordered earlier then later/);
    expect(calls.some((call) => call.init?.method === "POST")).toBe(false);
  });
});
