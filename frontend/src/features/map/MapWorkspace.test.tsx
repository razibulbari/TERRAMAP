import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { MapLayer } from "../../lib/api";
import { MapWorkspace } from "./MapWorkspace";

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

function geoJson() {
  return {
    layer: "syn-demo-grid",
    synthetic: true,
    crs: "EPSG:4326",
    note: "synthetic",
    data: { type: "FeatureCollection", features: [] },
  };
}

function mockFetch(options: { layers?: MapLayer[] | "fail"; dataFail?: boolean } = {}) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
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
  return calls;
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
