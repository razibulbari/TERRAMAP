/**
 * Layer registry abstraction.
 *
 * The API says what a layer is and whether it may be drawn. This module turns
 * that record into (a) an ordered list for the layer panel and (b) MapLibre
 * sources and layers. It refuses anything it cannot draw instead of guessing a
 * representation.
 *
 * A dataset is a scientific record. A layer is a derived publication artifact
 * over one version of it. The registry only ever holds layers.
 */

import type { LayerSpecification, SourceSpecification } from "maplibre-gl";

import type { MapLayer } from "../api";
import { mapPalette } from "./style";
import type { Theme } from "../../app/theme";

export type LayerRuntime = { visible: boolean; opacity: number };

export type LayerSpec = {
  slug: string;
  sourceId: string;
  layerId: string;
  source: SourceSpecification;
  layer: LayerSpecification;
};

export const SUPPORTED_SOURCE_TYPES = ["geojson", "mvt", "xyz"] as const;

export const UNAVAILABLE_REASONS: Record<string, string> = {
  SERVING_NOT_IMPLEMENTED: "No serving pathway is implemented for this source type.",
  RASTER_SERVING_NOT_IMPLEMENTED: "Raster (COG) serving is designed, not implemented.",
  NO_TILESET: "The layer has no tileset record, so no archive exists to serve.",
  NO_STAGED_SOURCE: "The layer has no staged PostGIS source, so it cannot be tiled.",
  PMTILES_DELIVERY_DEFERRED: "PMTiles archive delivery is deferred (ADR-018).",
  SYNTHETIC_LOCAL_ONLY: "A synthetic development layer is served only in the local environment.",
  CRS_NOT_SUPPORTED: "The source CRS cannot be drawn without a verified reprojection.",
  RASTER_ASSET_NOT_BOUND: "The raster layer is not bound to one immutable asset.",
  RASTER_TILE_MODE_UNSUPPORTED: "The raster layer is not configured for on-demand PNG tiles.",
  RASTER_PROFILE_MISSING: "The raster asset has no stored raster profile.",
  RASTER_PROFILE_INCOMPLETE: "The raster profile is missing dimensions or band count.",
  RASTER_RENDER_CONFIG_MISSING: "The raster layer has no display configuration.",
  RASTER_RENDER_CONFIG_INVALID: "The stored display configuration is invalid.",
  RENDER_CONFIG_INVALID: "The display configuration is invalid for this raster.",
  RENDER_CONFIG_BAND_NOT_FOUND: "The display configuration names a band the raster does not have.",
  RASTER_DTYPE_UNSUPPORTED: "Raster delivery does not support this sample type.",
  RASTER_FORMAT_UNSUPPORTED: "Raster delivery does not read this asset format.",
  RASTER_VERSION_MISMATCH: "The layer asset does not belong to its resolved dataset version.",
  RASTER_ASSET_ROLE_UNSUPPORTED: "This asset role is not a raster source for map delivery.",
  RASTER_ORIENTATION_UNSUPPORTED: "The raster is not north-up with a positive/negative pixel size.",
  CRS_UNKNOWN: "The raster asset has no declared CRS.",
  CRS_TRANSFORM_REFUSED: "The transformation to Web Mercator is refused.",
  REPROJECTION_VERTICAL_NOT_SUPPORTED:
    "Vertical or compound CRS conversion is blocked by V-02.",
};

export function reasonText(reason: string | null): string {
  if (!reason) return "No reason recorded.";
  return UNAVAILABLE_REASONS[reason] ?? reason;
}

export function isDrawable(layer: MapLayer): boolean {
  return (
    layer.renderable &&
    (SUPPORTED_SOURCE_TYPES as readonly string[]).includes(layer.source.type) &&
    Boolean(layer.source.url)
  );
}

/** Draw order: lowest display_order first, so later layers sit on top. */
export function sortLayers(layers: MapLayer[]): MapLayer[] {
  return [...layers].sort(
    (a, b) => a.display_order - b.display_order || a.title.localeCompare(b.title),
  );
}

/** Panel order: topmost layer first, which is the reverse of the draw order. */
export function panelOrder(layers: MapLayer[]): MapLayer[] {
  return sortLayers(layers).reverse();
}

export function moveLayer(
  layers: MapLayer[],
  slug: string,
  direction: "up" | "down",
): MapLayer[] {
  const ordered = panelOrder(layers);
  const index = ordered.findIndex((layer) => layer.slug === slug);
  if (index === -1) return layers;
  const target = direction === "up" ? index - 1 : index + 1;
  if (target < 0 || target >= ordered.length) return layers;
  const swapped = [...ordered];
  const moving = swapped[index];
  const other = swapped[target];
  if (!moving || !other) return layers;
  swapped[index] = other;
  swapped[target] = moving;
  const size = swapped.length;
  return swapped.map((layer, position) => ({
    ...layer,
    display_order: (size - position) * 10,
  }));
}

function absoluteUrl(url: string): string {
  if (/^[a-z]+:\/\//i.test(url)) return url;
  if (typeof window === "undefined") return url;
  // Do not use `new URL()` here: it percent-encodes the `{z}/{x}/{y}`
  // placeholders, which MapLibre must receive literally.
  const prefix = window.location.origin;
  return `${prefix}${url.startsWith("/") ? "" : "/"}${url}`;
}

export function geometryFamily(layer: MapLayer): "point" | "line" | "polygon" {
  const type = (layer.geometry_type ?? "").toLowerCase();
  if (type.includes("point")) return "point";
  if (type.includes("line")) return "line";
  return "polygon";
}

export function layerColor(layer: MapLayer, theme: Theme): string {
  const entry = layer.legend?.entries?.[0];
  if (entry?.color) return entry.color;
  return mapPalette(theme).axis;
}

export function buildLayerSpecs(
  layers: MapLayer[],
  runtime: Record<string, LayerRuntime>,
  theme: Theme,
  data: Record<string, unknown> = {},
): LayerSpec[] {
  const specs: LayerSpec[] = [];
  for (const layer of sortLayers(layers)) {
    const state = runtime[layer.slug] ?? { visible: false, opacity: 100 };
    if (!state.visible || !isDrawable(layer)) continue;
    if (!layer.source.url) continue;

    const sourceId = `tm-src-${layer.slug}`;
    const layerId = `tm-lyr-${layer.slug}`;
    const opacity = Math.min(100, Math.max(0, state.opacity)) / 100;

    if (layer.source.type === "xyz" && layer.kind === "raster") {
      const render = layer.render;
      const resampling =
        render?.config.mode === "categorical"
          ? "nearest"
          : render?.config.resampling === "bilinear"
            ? "linear"
            : "nearest";
      specs.push({
        slug: layer.slug,
        sourceId,
        layerId,
        source: {
          type: "raster",
          tiles: [absoluteUrl(layer.source.url)],
          tileSize: 256,
          minzoom: layer.tile.min_zoom,
          maxzoom: layer.tile.max_zoom,
          ...(layer.attribution ? { attribution: layer.attribution } : {}),
        },
        layer: {
          id: layerId,
          type: "raster",
          source: sourceId,
          metadata: { title: layer.title, kind: "raster" },
          paint: {
            "raster-opacity": opacity,
            "raster-fade-duration": 0,
            "raster-resampling": resampling,
          },
        },
      });
      continue;
    }

    // A GeoJSON layer needs its document; a tiled layer is fetched tile by tile
    // by the map engine, so the whole dataset is never downloaded.
    const tiled = layer.source.type === "mvt" && layer.tile.mode === "on_demand";
    const payload = tiled ? null : data[layer.slug];
    if (!tiled && !payload) continue;
    if (tiled && !layer.source.layer) continue;

    const color = layerColor(layer, theme);
    const family = geometryFamily(layer);
    const source: SourceSpecification = tiled
      ? {
          type: "vector",
          // MapLibre builds the request inside a worker, where a relative URL
          // cannot be parsed. Resolve it against the page origin here.
          tiles: [absoluteUrl(layer.source.url)],
          minzoom: layer.tile.min_zoom,
          maxzoom: layer.tile.max_zoom,
        }
      : { type: "geojson", data: payload as never };
    const sourceLayer = tiled ? { "source-layer": layer.source.layer as string } : {};

    specs.push({
      slug: layer.slug,
      sourceId,
      layerId,
      source,
      layer:
        family === "point"
          ? {
              id: layerId,
              type: "circle",
              source: sourceId,
              ...sourceLayer,
              metadata: { title: layer.title },
              paint: {
                "circle-color": color,
                "circle-opacity": opacity,
                "circle-radius": 4,
              },
            }
          : family === "line"
            ? {
                id: layerId,
                type: "line",
                source: sourceId,
                ...sourceLayer,
                metadata: { title: layer.title },
                paint: {
                  "line-color": color,
                  "line-opacity": opacity,
                  "line-width": 1.5,
                },
              }
            : {
                id: layerId,
                type: "fill",
                source: sourceId,
                ...sourceLayer,
                metadata: { title: layer.title },
                paint: {
                  "fill-color": color,
                  "fill-opacity": opacity * 0.35,
                  "fill-outline-color": color,
                },
              },
    });
  }
  return specs;
}

export function defaultRuntime(layers: MapLayer[]): Record<string, LayerRuntime> {
  const result: Record<string, LayerRuntime> = {};
  for (const layer of layers) {
    result[layer.slug] = { visible: isDrawable(layer), opacity: 100 };
  }
  return result;
}

export function formatCoordinate(lng: number, lat: number): string {
  if (!Number.isFinite(lng) || !Number.isFinite(lat)) return "—";
  const lon = `${Math.abs(lng).toFixed(5)}° ${lng < 0 ? "W" : "E"}`;
  const la = `${Math.abs(lat).toFixed(5)}° ${lat < 0 ? "S" : "N"}`;
  return `${lon}, ${la}`;
}
