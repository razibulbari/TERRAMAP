import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MapLayer } from "../../lib/api";
import { MapWorkspace } from "./MapWorkspace";

const auth = vi.hoisted(() => ({ roles: ["curator"] as string[] }));

vi.mock("../../app/AuthProvider", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      actor: {
        id: "00000000-0000-0000-0000-000000000001",
        email: "curator@terramap.local",
        roles: auth.roles,
        is_service: false,
      },
    },
    login: vi.fn(),
    logout: vi.fn(),
  }),
}));

type Handler = (event?: unknown) => void;

class FakeMap {
  static instances: FakeMap[] = [];
  handlers = new Map<string, Handler[]>();
  sources = new Map<string, unknown>();
  layers = new Map<string, unknown>();
  controls: string[] = [];
  zoomed: string | null = null;
  removed = false;
  style: unknown;

  constructor(public options: Record<string, unknown>) {
    FakeMap.instances.push(this);
  }

  on(event: string, handler: Handler) {
    const list = this.handlers.get(event) ?? [];
    list.push(handler);
    this.handlers.set(event, list);
    return this;
  }

  emit(event: string, payload?: unknown) {
    for (const handler of this.handlers.get(event) ?? []) handler(payload);
  }

  addControl(control: { kind?: string }, position?: string) {
    this.controls.push(`${control.kind ?? "control"}:${position ?? "?"}`);
    return this;
  }

  addSource(id: string, spec: unknown) {
    this.sources.set(id, spec);
  }

  removeSource(id: string) {
    this.sources.delete(id);
  }

  addLayer(spec: { id: string }) {
    this.layers.set(spec.id, spec);
  }

  removeLayer(id: string) {
    this.layers.delete(id);
  }

  getSource(id: string) {
    return this.sources.get(id) ?? null;
  }

  getLayer(id: string) {
    return this.layers.get(id) ?? null;
  }

  setStyle(style: unknown) {
    this.style = style;
    this.sources.clear();
    this.layers.clear();
    this.emit("style.load");
  }

  getZoom() {
    return 1.4;
  }

  zoomIn() {
    this.zoomed = "in";
  }

  zoomOut() {
    this.zoomed = "out";
  }

  jumpTo() {
    this.zoomed = "reset";
  }

  remove() {
    this.removed = true;
  }
}

class FakeControl {
  constructor(public options: Record<string, unknown> = {}) {}
}

vi.mock("maplibre-gl", () => ({
  Map: FakeMap,
  NavigationControl: class extends FakeControl {
    kind = "NavigationControl";
  },
  ScaleControl: class extends FakeControl {
    kind = "ScaleControl";
  },
  AttributionControl: class extends FakeControl {
    kind = "AttributionControl";
  },
}));

const DRAWABLE: MapLayer = {
  slug: "syn-demo-grid",
  title: "SYNTHETIC demo grid",
  kind: "vector",
  geometry_type: "Polygon",
  status: "published",
  display_order: 10,
  synthetic: true,
  dataset: {
    slug: "syn-01-dev-fixture",
    title: "SYNTHETIC FIXTURE",
    licence: { code: "SYNTH-DEV-FIXTURE-1.0", name: "Synthetic", attribution_required: false },
  },
  version: { label: "dev-0001", status: "published", crs: "EPSG:4326" },
  tile: { mode: "dynamic", format: null, cache_policy: "private_no_store", min_zoom: 0, max_zoom: 8 },
  source: { type: "geojson", url: "/api/v1/layers/syn-demo-grid/data" },
  renderable: true,
  unavailable_reason: null,
  extent: null,
  extent_source: null,
  legend: { kind: "categories", entries: [{ label: "Synthetic cell", color: "#4fb3a0" }] },
  attribution: "TERRAMAP development fixture",
};

const UNSUPPORTED: MapLayer = {
  ...DRAWABLE,
  slug: "raster-layer",
  title: "Raster layer",
  kind: "raster",
  source: { type: "cog", url: null },
  renderable: false,
  unavailable_reason: "RASTER_SERVING_NOT_IMPLEMENTED",
};

const RASTER: MapLayer = {
  ...DRAWABLE,
  slug: "syn-m023-raster",
  title: "SYNTHETIC raster surface",
  kind: "raster",
  geometry_type: null,
  display_order: 5,
  version: {
    label: "v0.1",
    status: "published",
    crs: "EPSG:32634",
    observation_start: "2024-01-01",
    observation_end: "2024-12-31",
    publication_date: "2025-02-03",
    resolution_text: "30 m synthetic grid",
  },
  tile: {
    mode: "on_demand",
    format: "png",
    cache_policy: "private_no_store",
    min_zoom: 0,
    max_zoom: 20,
  },
  source: {
    type: "xyz",
    url: "/api/v1/layers/syn-m023-raster/tiles/{z}/{x}/{y}.png?v=abc123",
  },
  legend: {
    kind: "categories",
    entries: [
      { label: "Synthetic class 1", color: "#4fb3a0", value: 1 },
      { label: "Synthetic class 2", color: "#6aa8d8", value: 2 },
    ],
  },
  origin: "source",
  asset_format: "GEOTIFF",
  asset_sha256: "a".repeat(64),
  raster: {
    width: 128,
    height: 128,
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
    config: {
      mode: "categorical",
      band: 0,
      categories: [
        { value: 1, color: "#4fb3a0", label: "Class 1" },
        { value: 2, color: "#6aa8d8", label: "Class 2" },
      ],
      resampling: "nearest",
    },
    config_version: 1,
    key: "abc123",
    modes: ["grayscale", "ramp", "categorical", "rgb"],
    ramps: ["greys", "terrain"],
    resampling: ["nearest", "bilinear"],
  },
};

function geoJson() {
  return {
    layer: "syn-demo-grid",
    synthetic: true,
    crs: "EPSG:4326",
    note: "synthetic",
    data: { type: "FeatureCollection", features: [] },
  };
}

function mockFetch(
  options: {
    layers?: MapLayer[] | "fail";
    dataFail?: boolean;
    renderUpdate?: (url: string, init?: RequestInit) => MapLayer;
  } = {},
) {
  const calls: string[] = [];
  const requestCalls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(url);
      requestCalls.push({ url, init });
      if (url.split("?")[0]?.endsWith("/temporal/datasets")) {
        return Promise.resolve(
          new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (init?.method === "PUT" && url.endsWith("/render") && options.renderUpdate) {
        return Promise.resolve(
          new Response(JSON.stringify(options.renderUpdate(url, init)), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (options.layers === "fail" && url.endsWith("/layers")) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "boom", code: "INTERNAL_ERROR" }), {
            status: 500,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/layers")) {
        return Promise.resolve(
          new Response(JSON.stringify(options.layers ?? [DRAWABLE]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/data")) {
        return Promise.resolve(
          options.dataFail
            ? new Response("missing", { status: 404 })
            : new Response(JSON.stringify(geoJson()), {
                status: 200,
                headers: { "Content-Type": "application/json" },
              }),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );
  return Object.assign(calls, { requests: requestCalls });
}

async function ready(): Promise<FakeMap> {
  await waitFor(() => expect(FakeMap.instances.length).toBeGreaterThan(0));
  const map = FakeMap.instances[FakeMap.instances.length - 1];
  if (!map) throw new Error("the map was not created");
  map.emit("load");
  return map;
}

beforeEach(() => {
  FakeMap.instances = [];
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("map workspace", () => {
  it("creates the map with an empty styled basemap and removes it on unmount", async () => {
    mockFetch();
    const { unmount } = render(<MapWorkspace />);
    const map = await ready();

    expect(screen.getByTestId("map-canvas")).toBeInTheDocument();
    const style = map.options.style as { layers: { id: string }[] };
    expect(style.layers[0]?.id).toBe("terramap-background");
    expect(map.controls).toContain("NavigationControl:top-right");
    expect(map.controls).toContain("ScaleControl:bottom-left");

    unmount();
    expect(map.removed).toBe(true);
  });

  it("adds a drawable layer and removes it when the toggle is cleared", async () => {
    mockFetch();
    render(<MapWorkspace />);
    const map = await ready();

    await waitFor(() => expect(map.getLayer("tm-lyr-syn-demo-grid")).toBeTruthy());
    expect(map.getSource("tm-src-syn-demo-grid")).toEqual({
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });

    const toggle = screen.getByRole("checkbox", { name: /SYNTHETIC demo grid/ });
    expect(toggle).toBeChecked();
    fireEvent.click(toggle);
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-demo-grid")).toBeFalsy());
  });

  it("changes fill opacity", async () => {
    mockFetch();
    render(<MapWorkspace />);
    const map = await ready();
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-demo-grid")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Opacity for SYNTHETIC demo grid"), {
      target: { value: "40" },
    });

    await waitFor(() => {
      const spec = map.getLayer("tm-lyr-syn-demo-grid") as
        | { paint?: Record<string, number> }
        | undefined;
      expect(spec?.paint?.["fill-opacity"] ?? -1).toBeCloseTo(0.14);
    });
  });

  it("reports the cursor position and zoom", async () => {
    mockFetch();
    render(<MapWorkspace />);
    const map = await ready();

    expect(screen.getByTestId("cursor-readout")).toHaveTextContent("—");
    map.emit("mousemove", { lngLat: { lng: 88.5, lat: 22.25 } });
    await waitFor(() =>
      expect(screen.getByTestId("cursor-readout")).toHaveTextContent("88.50000° E, 22.25000° N"),
    );
    expect(screen.getByTestId("zoom-readout")).toHaveTextContent("1.40");
  });

  it("explains an unsupported layer and disables its controls", async () => {
    mockFetch({ layers: [UNSUPPORTED] });
    render(<MapWorkspace />);
    await ready();

    expect(await screen.findByText(/Raster \(COG\) serving is designed/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Raster layer/ })).toBeDisabled();
  });

  it("shows an empty registry without inventing a layer", async () => {
    mockFetch({ layers: [] });
    render(<MapWorkspace />);
    await ready();

    expect(await screen.findByText("No map layer is published")).toBeInTheDocument();
    expect(screen.getByText(/registry is empty for this account/)).toBeInTheDocument();
  });

  it("reports a layer whose source did not load", async () => {
    mockFetch({ dataFail: true });
    render(<MapWorkspace />);
    const map = await ready();

    expect(await screen.findByText(/The source did not load: HTTP 404/)).toBeInTheDocument();
    expect(map.getLayer("tm-lyr-syn-demo-grid")).toBeFalsy();
  });

  it("offers a retry when the registry request fails", async () => {
    mockFetch({ layers: "fail" });
    render(<MapWorkspace />);
    await ready();

    expect(await screen.findByText("The layer registry failed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("wires the toolbar buttons to the map engine", async () => {
    mockFetch({ layers: [] });
    render(<MapWorkspace />);
    const map = await ready();

    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(map.zoomed).toBe("in");
    fireEvent.click(screen.getByRole("button", { name: "Zoom out" }));
    expect(map.zoomed).toBe("out");
    fireEvent.click(screen.getByRole("button", { name: "Reset view to the whole world" }));
    expect(map.zoomed).toBe("reset");
  });
});

describe("raster layer workspace", () => {
  it("draws a published raster layer as a MapLibre raster source and removes it on toggle", async () => {
    mockFetch({ layers: [RASTER] });
    render(<MapWorkspace />);
    const map = await ready();

    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());
    const source = map.getSource("tm-src-syn-m023-raster") as
      | { type?: string; tiles?: string[]; tileSize?: number }
      | undefined;
    expect(source?.type).toBe("raster");
    expect(source?.tileSize).toBe(256);
    expect(source?.tiles?.[0]).toContain(
      "/api/v1/layers/syn-m023-raster/tiles/{z}/{x}/{y}.png?v=abc123",
    );
    const layer = map.getLayer("tm-lyr-syn-m023-raster") as
      | { type?: string; paint?: Record<string, unknown> }
      | undefined;
    expect(layer?.type).toBe("raster");
    expect(layer?.paint?.["raster-opacity"]).toBe(1);
    expect(layer?.paint?.["raster-resampling"]).toBe("nearest");

    fireEvent.click(screen.getByRole("checkbox", { name: /SYNTHETIC raster surface/ }));
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeFalsy());
  });

  it("shows raster metadata, separates observation and publication dates, and changes opacity", async () => {
    mockFetch({ layers: [RASTER] });
    render(<MapWorkspace />);
    const map = await ready();
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: /Details for SYNTHETIC raster surface/ }));
    expect(await screen.findByText("2024-01-01 to 2024-12-31")).toBeInTheDocument();
    expect(screen.getByText("2025-02-03")).toBeInTheDocument();
    expect(screen.getByText("Observation date")).toBeInTheDocument();
    expect(screen.getByText("Publication date")).toBeInTheDocument();
    expect(screen.getAllByText("EPSG:32634").length).toBeGreaterThan(0);
    expect(screen.getByText("128 × 128 pixels")).toBeInTheDocument();
    expect(screen.getByText("uint8")).toBeInTheDocument();
    expect(screen.queryByText("Not declared")).not.toBeInTheDocument();
    expect(screen.getByText(/source asset/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Opacity for SYNTHETIC raster surface"), {
      target: { value: "35" },
    });
    await waitFor(() => {
      const spec = map.getLayer("tm-lyr-syn-m023-raster") as
        | { paint?: Record<string, number> }
        | undefined;
      expect(spec?.paint?.["raster-opacity"]).toBeCloseTo(0.35);
    });
  });

  it("removes a layer from the workspace, restores it, and resets layer state", async () => {
    mockFetch({ layers: [RASTER] });
    render(<MapWorkspace />);
    const map = await ready();
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());

    fireEvent.click(
      screen.getByRole("button", { name: /Remove SYNTHETIC raster surface from the workspace/ }),
    );
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeFalsy());
    expect(screen.getByText("Removed from this workspace")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /Restore SYNTHETIC raster surface to the workspace/ }),
    );
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Opacity for SYNTHETIC raster surface"), {
      target: { value: "25" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Reset layer/ }));
    await waitFor(() => {
      const spec = map.getLayer("tm-lyr-syn-m023-raster") as
        | { paint?: Record<string, number> }
        | undefined;
      expect(spec?.paint?.["raster-opacity"]).toBeCloseTo(1);
    });
  });

  it("updates the display configuration and reloads the raster source with the new render key", async () => {
    const updated: MapLayer = {
      ...RASTER,
      source: {
        type: "xyz",
        url: "/api/v1/layers/syn-m023-raster/tiles/{z}/{x}/{y}.png?v=def456",
      },
      render: {
        ...RASTER.render!,
        config_version: 2,
        key: "def456",
        config: {
          mode: "ramp",
          band: 0,
          ramp: "terrain",
          display_min: 0,
          display_max: 200,
          resampling: "nearest",
        },
      },
    };
    const calls = mockFetch({
      layers: [RASTER],
      renderUpdate: () => updated,
    });
    render(<MapWorkspace />);
    const map = await ready();
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: /Details for SYNTHETIC raster surface/ }));
    fireEvent.change(screen.getByLabelText("Rendering mode"), { target: { value: "ramp" } });
    fireEvent.change(screen.getByLabelText("Color ramp"), { target: { value: "terrain" } });
    fireEvent.change(screen.getByLabelText("Display minimum"), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText("Display maximum"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: /Apply display configuration/ }));

    await waitFor(() =>
      expect(screen.getByText(/Display configuration version 2 applied/)).toBeInTheDocument(),
    );
    const put = calls.requests.find((call) => call.init?.method === "PUT");
    expect(put?.url).toContain("/layers/syn-m023-raster/render");
    expect(JSON.parse(String(put?.init?.body))).toMatchObject({
      config: { mode: "ramp", ramp: "terrain", display_min: 0, display_max: 200 },
    });
    await waitFor(() => {
      const source = map.getSource("tm-src-syn-m023-raster") as { tiles?: string[] } | undefined;
      expect(source?.tiles?.[0]).toContain("?v=def456");
    });
    // The confirmation must survive the prop refresh that follows the update.
    await waitFor(() =>
      expect(screen.getByText(/Display configuration version 2 applied/)).toBeInTheDocument(),
    );
    expect(screen.getByText(/config v2/)).toBeInTheDocument();
  });

  it("shows a loading state and a tile error without failing the map engine", async () => {
    mockFetch({ layers: [RASTER] });
    render(<MapWorkspace />);
    const map = await ready();
    await waitFor(() => expect(map.getLayer("tm-lyr-syn-m023-raster")).toBeTruthy());

    map.emit("sourcedataloading", { sourceId: "tm-src-syn-m023-raster" });
    expect(await screen.findByText("loading tiles")).toBeInTheDocument();
    map.emit("error", {
      sourceId: "tm-src-syn-m023-raster",
      error: { name: "Error", message: "tile endpoint refused" },
    });
    expect(await screen.findByText("tile error")).toBeInTheDocument();
    expect(screen.getByText(/A tile request failed: tile endpoint refused/)).toBeInTheDocument();
    expect(screen.getByText("map ready")).toBeInTheDocument();
  });

  it("shows read-only rendering controls for a viewer", async () => {
    auth.roles = ["viewer"];
    mockFetch({ layers: [RASTER] });
    try {
      render(<MapWorkspace />);
      await ready();
      fireEvent.click(screen.getByRole("button", { name: /Details for SYNTHETIC raster surface/ }));
      expect(
        await screen.findByText(/Changing the published display configuration needs a curator/),
      ).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /Apply display configuration/ })).toBeNull();
    } finally {
      auth.roles = ["curator"];
    }
  });
});
