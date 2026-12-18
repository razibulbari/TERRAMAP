import { describe, expect, it } from "vitest";

import type { MapLayer } from "../api";
import {
  buildLayerSpecs,
  defaultRuntime,
  formatCoordinate,
  isDrawable,
  moveLayer,
  panelOrder,
  reasonText,
  sortLayers,
} from "./layers";

function layer(overrides: Partial<MapLayer> = {}): MapLayer {
  return {
    slug: "demo",
    title: "Demo layer",
    kind: "vector",
    geometry_type: "Polygon",
    status: "published",
    display_order: 10,
    synthetic: false,
    dataset: {
      slug: "demo-dataset",
      title: "Demo dataset",
      licence: { code: "CC-BY-4.0", name: "CC BY 4.0", attribution_required: true },
    },
    version: { label: "v1", status: "published", crs: "EPSG:4326" },
    tile: {
      mode: "dynamic",
      format: null,
      cache_policy: "private_no_store",
      min_zoom: 0,
      max_zoom: 14,
    },
    source: { type: "geojson", url: "/api/v1/layers/demo/data" },
    renderable: true,
    unavailable_reason: null,
    extent: null,
    extent_source: null,
    legend: { kind: "categories", entries: [{ label: "Cell", color: "#4fb3a0" }] },
    attribution: "TERRAMAP — CC BY 4.0",
    ...overrides,
  };
}

describe("layer registry", () => {
  it("draws in display order and lists topmost first", () => {
    const layers = sortLayers([
      layer({ slug: "b", display_order: 20 }),
      layer({ slug: "a", display_order: 10 }),
    ]);
    expect(layers.map((item) => item.slug)).toEqual(["a", "b"]);
    expect(panelOrder(layers).map((item) => item.slug)).toEqual(["b", "a"]);
  });

  it("reorders and renumbers, and refuses to move past an edge", () => {
    const layers = [
      layer({ slug: "a", display_order: 10 }),
      layer({ slug: "b", display_order: 20 }),
      layer({ slug: "c", display_order: 30 }),
    ];
    const moved = moveLayer(layers, "a", "up");
    expect(panelOrder(moved).map((item) => item.slug)).toEqual(["c", "a", "b"]);
    expect(sortLayers(moved).map((item) => item.display_order)).toEqual([10, 20, 30]);

    // The top layer cannot move up, and the bottom cannot move down.
    expect(moveLayer(layers, "c", "up")).toBe(layers);
    expect(moveLayer(layers, "a", "down")).toBe(layers);
  });

  it("accepts only sources it can draw", () => {
    expect(isDrawable(layer())).toBe(true);
    expect(isDrawable(layer({ renderable: false }))).toBe(false);
    expect(isDrawable(layer({ source: { type: "pmtiles", url: null } }))).toBe(false);
    expect(isDrawable(layer({ source: { type: "cog", url: "/cog" } }))).toBe(false);
    expect(isDrawable(layer({ source: { type: "geojson", url: null } }))).toBe(false);
  });

  it("builds a fill layer only when data has arrived", () => {
    const items = [layer()];
    const runtime = { demo: { visible: true, opacity: 50 } };
    expect(buildLayerSpecs(items, runtime, "dark", {})).toEqual([]);

    const specs = buildLayerSpecs(items, runtime, "dark", {
      demo: { type: "FeatureCollection", features: [] },
    });
    expect(specs).toHaveLength(1);
    const spec = specs[0];
    if (!spec) throw new Error("expected one layer spec");
    expect(spec.layerId).toBe("tm-lyr-demo");
    expect(spec.sourceId).toBe("tm-src-demo");
    expect(spec.layer.type).toBe("fill");
    const paint = (spec.layer as { paint?: Record<string, number> }).paint ?? {};
    expect(paint["fill-opacity"]).toBeCloseTo(0.175);
  });

  it("draws a tiled layer without downloading its data", () => {
    const tiled = layer({
      source: {
        type: "mvt",
        url: "/api/v1/layers/demo/tiles/{z}/{x}/{y}.mvt",
        layer: "demo",
      },
      tile: {
        mode: "on_demand",
        format: "mvt",
        cache_policy: "private_no_store",
        min_zoom: 0,
        max_zoom: 14,
      },
    });
    const specs = buildLayerSpecs([tiled], { demo: { visible: true, opacity: 100 } }, "dark", {});
    expect(specs).toHaveLength(1);
    const spec = specs[0];
    if (!spec) throw new Error("expected one layer spec");
    expect(spec.source.type).toBe("vector");
    if (spec.source.type !== "vector") throw new Error("expected a vector source");
    // The tile template must be absolute, because MapLibre requests it from a worker.
    expect(spec.source.tiles?.[0]).toMatch(/^https?:\/\//);
    expect(spec.source.tiles?.[0]).toContain("/api/v1/layers/demo/tiles/{z}/{x}/{y}.mvt");
    expect((spec.layer as { "source-layer"?: string })["source-layer"]).toBe("demo");
  });

  it("skips a tiled layer the backend did not label", () => {
    const unlabelled = layer({
      source: { type: "mvt", url: "/api/v1/layers/demo/tiles/{z}/{x}/{y}.mvt" },
    });
    expect(
      buildLayerSpecs([unlabelled], { demo: { visible: true, opacity: 100 } }, "dark", {}),
    ).toEqual([]);
  });

  it("skips a hidden or unsupported layer", () => {
    const items = [layer(), layer({ slug: "raster", source: { type: "cog", url: null }, renderable: false })];
    const specs = buildLayerSpecs(items, { demo: { visible: false, opacity: 100 } }, "dark", {
      demo: {},
      raster: {},
    });
    expect(specs).toEqual([]);
  });

  it("starts only drawable layers visible", () => {
    const runtime = defaultRuntime([
      layer(),
      layer({ slug: "locked", renderable: false }),
    ]);
    expect(runtime["demo"]?.visible).toBe(true);
    expect(runtime["locked"]?.visible).toBe(false);
    expect(runtime["demo"]?.opacity).toBe(100);
  });

  it("explains a missing reason instead of inventing one", () => {
    expect(reasonText(null)).toBe("No reason recorded.");
    expect(reasonText("NO_TILESET")).toMatch(/tileset/);
    expect(reasonText("SOMETHING_NEW")).toBe("SOMETHING_NEW");
  });

  it("formats a cursor position with a hemisphere", () => {
    expect(formatCoordinate(88.123456, 22.5)).toBe("88.12346° E, 22.50000° N");
    expect(formatCoordinate(-0.5, -33.25)).toBe("0.50000° W, 33.25000° S");
    expect(formatCoordinate(Number.NaN, 1)).toBe("—");
  });
});

describe("raster layer registry", () => {
  const raster = layer({
    slug: "raster",
    title: "Raster",
    kind: "raster",
    geometry_type: null,
    source: {
      type: "xyz",
      url: "/api/v1/layers/raster/tiles/{z}/{x}/{y}.png?v=abc",
    },
    tile: {
      mode: "on_demand",
      format: "png",
      cache_policy: "private_no_store",
      min_zoom: 0,
      max_zoom: 18,
    },
    render: {
      config: { mode: "categorical", band: 0, categories: [{ value: 1, color: "#4fb3a0" }] },
      config_version: 1,
      key: "abc",
      modes: ["grayscale", "ramp", "categorical"],
      ramps: ["greys"],
      resampling: ["nearest", "bilinear"],
    },
  });

  it("accepts a published XYZ raster source", () => {
    expect(isDrawable(raster)).toBe(true);
    expect(isDrawable({ ...raster, source: { type: "xyz", url: null } })).toBe(false);
  });

  it("builds a raster source and layer, forcing nearest for categorical data", () => {
    const specs = buildLayerSpecs(
      [raster],
      { raster: { visible: true, opacity: 60 } },
      "dark",
      {},
    );
    expect(specs).toHaveLength(1);
    const spec = specs[0];
    if (!spec) throw new Error("expected one layer spec");
    expect(spec.source.type).toBe("raster");
    if (spec.source.type !== "raster") throw new Error("expected a raster source");
    expect(spec.source.tileSize).toBe(256);
    expect(spec.source.tiles?.[0]).toContain("/api/v1/layers/raster/tiles/{z}/{x}/{y}.png?v=abc");
    expect(spec.layer.type).toBe("raster");
    const paint = (spec.layer as { paint?: Record<string, unknown> }).paint ?? {};
    expect(paint["raster-opacity"]).toBeCloseTo(0.6);
    expect(paint["raster-resampling"]).toBe("nearest");
  });

  it("uses linear display resampling only for a continuous bilinear configuration", () => {
    const continuous = {
      ...raster,
      render: {
        ...raster.render!,
        config: {
          mode: "ramp" as const,
          band: 0,
          ramp: "terrain",
          display_min: 0,
          display_max: 10,
          resampling: "bilinear" as const,
        },
      },
    };
    const specs = buildLayerSpecs(
      [continuous],
      { raster: { visible: true, opacity: 100 } },
      "dark",
      {},
    );
    const paint = (specs[0]?.layer as { paint?: Record<string, unknown> } | undefined)?.paint ?? {};
    expect(paint["raster-resampling"]).toBe("linear");
  });

  it("explains new raster refusal reasons", () => {
    expect(reasonText("RASTER_RENDER_CONFIG_MISSING")).toMatch(/display configuration/);
    expect(reasonText("CRS_UNKNOWN")).toMatch(/no declared CRS/);
    expect(reasonText("REPROJECTION_VERTICAL_NOT_SUPPORTED")).toMatch(/V-02/);
  });
});
