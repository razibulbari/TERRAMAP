import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Map as MapLibreMap, MapGeoJSONFeature } from "maplibre-gl";

import { useAuth } from "../../app/AuthProvider";
import { useTheme, type Theme } from "../../app/theme";
import { Badge, Button, Panel } from "../../components/ui";
import { api, ApiError, type LayerFeatureItem, type MapLayer } from "../../lib/api";
import {
  buildLayerSpecs,
  defaultRuntime,
  formatCoordinate,
  isDrawable,
  moveLayer,
  sortLayers,
  type LayerRuntime,
} from "../../lib/map/layers";
import {
  DEFAULT_BEARING,
  DEFAULT_CENTER,
  DEFAULT_PITCH,
  DEFAULT_ZOOM,
  NO_BASEMAP_ATTRIBUTION,
  emptyStyle,
} from "../../lib/map/style";
import { FeatureExplorer } from "./FeatureExplorer";
import { LayerPanel } from "./LayerPanel";
import { TemporalPanel } from "./TemporalPanel";

type EngineState = "loading" | "ready" | "failed";

const EMPTY_RUNTIME: Record<string, LayerRuntime> = {};
const SELECTION_SOURCE = "tm-selection";
const SELECTION_LAYER = "tm-selection-outline";

export type LayerDeliveryStats = {
  slug: string;
  sourceType: string;
  requests: number;
  lastMs: number | null;
  lastStatus: "pending" | "ok" | "error";
  errors: number;
  /** Requests the map engine cancelled, usually because the view moved. */
  aborted: number;
};

export type MapStats = {
  zoom: number;
  tiles: Record<string, LayerDeliveryStats>;
};

export type MapWorkspaceProps = {
  heading?: string;
  lead?: string;
  warning?: string;
  defaultCenter?: [number, number];
  defaultZoom?: number;
  showProvenance?: boolean;
  onStats?: (stats: MapStats) => void;
};

type Inspection = {
  slug: string;
  title: string;
  featureRef: string;
  properties: Record<string, unknown>;
  authoritative: boolean;
  note: string | null;
  loading: boolean;
  error: string | null;
};

type Candidate = { slug: string; title: string; featureRef: string };

type Geometry = { type: string; coordinates: unknown };

function coordinateBounds(geometry: Geometry | null): number[][] | null {
  if (!geometry) return null;
  const points: number[][] = [];
  const walk = (value: unknown) => {
    if (Array.isArray(value) && value.length >= 2 && typeof value[0] === "number") {
      points.push([value[0] as number, value[1] as number]);
      return;
    }
    if (Array.isArray(value)) value.forEach(walk);
  };
  walk(geometry.coordinates);
  return points.length ? points : null;
}

export function MapWorkspace({
  heading = "Map Explorer",
  lead = "An interactive workspace for published map layers. There is no basemap provider: the background is neutral and carries a coordinate grid only, so that no unlicensed tile service is drawn.",
  warning,
  defaultCenter,
  defaultZoom,
  showProvenance = false,
  onStats,
}: MapWorkspaceProps = {}) {
  const { theme } = useTheme();
  const { state: authState } = useAuth();
  const canEditRender =
    authState.status === "authenticated" &&
    (authState.actor.roles.includes("curator") || authState.actor.roles.includes("admin"));
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const appliedRef = useRef<{ layerId: string; sourceId: string }[]>([]);
  const engineRef = useRef<EngineState>("loading");
  const themeRef = useRef(theme);
  themeRef.current = theme;
  const appliedThemeRef = useRef<Theme | null>(null);
  const tileStartRef = useRef<Record<string, number>>({});
  const statsRef = useRef<MapStats>({ zoom: defaultZoom ?? DEFAULT_ZOOM, tiles: {} });
  const boundsRef = useRef<number[] | null>(null);
  const layersRef = useRef<MapLayer[] | null>(null);
  const onStatsRef = useRef(onStats);
  onStatsRef.current = onStats;

  const [engine, setEngine] = useState<EngineState>("loading");
  const [engineMessage, setEngineMessage] = useState<string | null>(null);
  const [styleEpoch, setStyleEpoch] = useState(0);

  const [layers, setLayers] = useState<MapLayer[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [runtime, setRuntime] = useState<Record<string, LayerRuntime>>(EMPTY_RUNTIME);
  const [data, setData] = useState<Record<string, unknown>>({});
  const [failures, setFailures] = useState<Record<string, string>>({});
  const [tileStates, setTileStates] = useState<Record<string, "pending" | "ok" | "error">>({});
  const [removed, setRemoved] = useState<Record<string, boolean>>({});
  const [selected, setSelected] = useState<string | null>(null);

  const [cursor, setCursor] = useState<{ lng: number; lat: number } | null>(null);
  const [zoom, setZoom] = useState(defaultZoom ?? DEFAULT_ZOOM);
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);

  const [explorerItems, setExplorerItems] = useState<LayerFeatureItem[]>([]);
  const [explorerLoading, setExplorerLoading] = useState(false);
  const [explorerError, setExplorerError] = useState<string | null>(null);
  const [explorerTruncated, setExplorerTruncated] = useState(false);
  const [moveEpoch, setMoveEpoch] = useState(0);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  layersRef.current = layers;

  const initialView = useMemo(
    () => ({
      center: defaultCenter ?? DEFAULT_CENTER,
      zoom: defaultZoom ?? DEFAULT_ZOOM,
    }),
    // The demo view is fixed; a caller that never passes a view keeps the old one.
    [defaultCenter?.[0], defaultCenter?.[1], defaultZoom],
  );

  function updateEngine(next: EngineState) {
    engineRef.current = next;
    setEngine(next);
  }

  function publishStats() {
    if (onStatsRef.current) onStatsRef.current({ ...statsRef.current });
  }

  const recordTile = useCallback((slug: string, durationMs: number, sourceType = "mvt") => {
    const entry = statsRef.current.tiles[slug] ?? {
      slug,
      sourceType,
      requests: 0,
      lastMs: null,
      lastStatus: "ok" as const,
      errors: 0,
      aborted: 0,
    };
    statsRef.current.tiles[slug] = {
      ...entry,
      sourceType,
      requests: entry.requests + 1,
      lastMs: Math.round(durationMs * 10) / 10,
      lastStatus: "ok",
    };
    publishStats();
  }, []);

  const recordTileFailure = useCallback(
    (slug: string, aborted: boolean, sourceType = "mvt") => {
      const entry = statsRef.current.tiles[slug] ?? {
        slug,
        sourceType,
        requests: 0,
        lastMs: null,
        lastStatus: "pending" as const,
        errors: 0,
        aborted: 0,
      };
      statsRef.current.tiles[slug] = aborted
        ? { ...entry, aborted: entry.aborted + 1 }
        : {
            ...entry,
            requests: entry.requests + 1,
            lastStatus: "error",
            errors: entry.errors + 1,
          };
      publishStats();
    },
    [],
  );

  // --- layer registry -----------------------------------------------------

  useEffect(() => {
    let cancelled = false;
    setLoadError(null);
    api
      .layers()
      .then((items) => {
        if (cancelled) return;
        const ordered = sortLayers(items);
        setLayers(ordered);
        setRuntime(defaultRuntime(ordered));
        setSelected((current) => {
          if (current && ordered.some((layer) => layer.slug === current)) return current;
          return ordered.find((layer) => isDrawable(layer))?.slug ?? ordered[0]?.slug ?? null;
        });
        statsRef.current.tiles = Object.fromEntries(
          ordered
            .filter((layer) => layer.source.type === "mvt" || layer.source.type === "xyz")
            .map((layer) => [
              layer.slug,
              {
                slug: layer.slug,
                sourceType: layer.source.type,
                requests: 0,
                lastMs: null,
                lastStatus: "pending" as const,
                errors: 0,
                aborted: 0,
              },
            ]),
        );
        publishStats();
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setLoadError(
          error instanceof ApiError
            ? `${error.code} (${error.status})`
            : "The layer registry could not be read.",
        );
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reloadKey]);

  // Only a GeoJSON source is fetched as one document. A tiled layer is left to
  // the map engine, so a large layer is never downloaded in full.
  useEffect(() => {
    if (!layers) return;
    let cancelled = false;
    setData({});
    setFailures({});

    for (const layer of layers) {
      const url = layer.source.url;
      if (!isDrawable(layer) || !url || layer.source.type !== "geojson") continue;
      fetch(url, { credentials: "include", headers: { Accept: "application/json" } })
        .then((response) => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return response.json() as Promise<{ data?: unknown }>;
        })
        .then((body) => {
          if (cancelled) return;
          setData((current) => ({ ...current, [layer.slug]: body.data }));
        })
        .catch((error: unknown) => {
          if (cancelled) return;
          setFailures((current) => ({
            ...current,
            [layer.slug]: `The source did not load: ${
              error instanceof Error ? error.message : "unknown error"
            }`,
          }));
        });
    }

    return () => {
      cancelled = true;
    };
  }, [layers]);

  // --- authoritative feature record ---------------------------------------

  const showFeature = useCallback(
    async (slug: string, featureRef: string, title: string) => {
      setInspection({
        slug,
        title,
        featureRef,
        properties: {},
        authoritative: false,
        note: null,
        loading: true,
        error: null,
      });
      try {
        const detail = await api.layerFeature(slug, featureRef);
        setInspection({
          slug,
          title,
          featureRef,
          properties: detail.properties,
          authoritative: detail.authoritative,
          note: detail.note,
          loading: false,
          error: null,
        });
        const map = mapRef.current;
        const points = coordinateBounds(detail.geometry);
        if (map && points) {
          const xs = points.map((point) => Number(point[0]));
          const ys = points.map((point) => Number(point[1]));
          map.fitBounds(
            [
              [Math.min(...xs), Math.min(...ys)],
              [Math.max(...xs), Math.max(...ys)],
            ],
            { padding: 80, maxZoom: 16, duration: 400 },
          );
        }
      } catch (error) {
        setInspection((current) =>
          current
            ? {
                ...current,
                loading: false,
                error:
                  error instanceof ApiError
                    ? `${error.code} (${error.status})`
                    : "The feature record could not be read.",
              }
            : current,
        );
      }
    },
    [],
  );

  // --- map engine ---------------------------------------------------------

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    let cancelled = false;
    let map: MapLibreMap | null = null;

    void (async () => {
      try {
        const maplibre = await import("maplibre-gl");
        if (cancelled) return;

        map = new maplibre.Map({
          container,
          style: emptyStyle(themeRef.current),
          center: initialView.center,
          zoom: initialView.zoom,
          pitch: DEFAULT_PITCH,
          bearing: DEFAULT_BEARING,
          attributionControl: false,
          keyboard: true,
        });
        mapRef.current = map;
        appliedThemeRef.current = themeRef.current;

        map.addControl(new maplibre.NavigationControl({ showCompass: true }), "top-right");
        map.addControl(
          new maplibre.ScaleControl({ maxWidth: 120, unit: "metric" }),
          "bottom-left",
        );
        map.addControl(
          new maplibre.AttributionControl({ compact: true, customAttribution: NO_BASEMAP_ATTRIBUTION }),
          "bottom-right",
        );

        map.on("load", () => {
          if (cancelled) return;
          updateEngine("ready");
        });

        map.on("style.load", () => {
          if (cancelled) return;
          setStyleEpoch((value) => value + 1);
        });

        const layerFor = (slug: string) =>
          layersRef.current?.find((layer) => layer.slug === slug) ?? null;

        map.on("sourcedataloading", (event) => {
          if (!event.sourceId?.startsWith("tm-src-")) return;
          const slug = event.sourceId.slice("tm-src-".length);
          const sourceType = layerFor(slug)?.source.type;
          if (sourceType !== "mvt" && sourceType !== "xyz") return;
          tileStartRef.current[event.sourceId] = performance.now();
          setTileStates((current) => ({ ...current, [slug]: "pending" }));
        });

        map.on("sourcedata", (event) => {
          if (!event.sourceId?.startsWith("tm-src-")) return;
          const started = tileStartRef.current[event.sourceId];
          if (started === undefined) return;
          const slug = event.sourceId.slice("tm-src-".length);
          const sourceType = layerFor(slug)?.source.type;
          if (sourceType !== "mvt" && sourceType !== "xyz") return;
          delete tileStartRef.current[event.sourceId];
          recordTile(slug, performance.now() - started, sourceType);
          setTileStates((current) => ({ ...current, [slug]: "ok" }));
          setFailures((current) => {
            if (!current[slug]?.startsWith("A tile request failed")) return current;
            const next = { ...current };
            delete next[slug];
            return next;
          });
        });

        map.on("mousemove", (event) => {
          setCursor({ lng: event.lngLat.lng, lat: event.lngLat.lat });
        });

        map.on("click", (event) => {
          const hits = (map?.queryRenderedFeatures(event.point) ?? []).filter((feature) =>
            feature.layer.id.startsWith("tm-lyr-"),
          );
          if (!hits.length) {
            setInspection(null);
            setCandidates([]);
            return;
          }
          const found: Candidate[] = [];
          for (const hit of hits as MapGeoJSONFeature[]) {
            const slug = hit.layer.id.replace("tm-lyr-", "");
            const title =
              (hit.layer.metadata as { title?: string } | undefined)?.title ?? slug;
            const properties = (hit.properties ?? {}) as Record<string, unknown>;
            const featureRef = String(
              hit.id ?? properties.feature_ref ?? properties.id ?? "",
            );
            if (!featureRef) continue;
            if (found.some((item) => item.slug === slug && item.featureRef === featureRef)) {
              continue;
            }
            found.push({ slug, title, featureRef });
          }
          setCandidates(found);
          if (found[0]) void showFeature(found[0].slug, found[0].featureRef, found[0].title);
        });

        map.on("mouseout", () => setCursor(null));
        map.on("zoom", () => {
          const value = map?.getZoom() ?? DEFAULT_ZOOM;
          setZoom(value);
          statsRef.current.zoom = value;
          publishStats();
        });
        map.on("moveend", () => {
          const bounds = map?.getBounds();
          boundsRef.current = bounds
            ? [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()]
            : null;
          setMoveEpoch((value) => value + 1);
        });

        map.on("error", (event) => {
          const detail = event as unknown as { error?: Error; sourceId?: string };
          const message = detail.error?.message ?? "The map engine reported an error.";
          if (detail.sourceId?.startsWith("tm-src-")) {
            // A view change cancels in-flight tile requests. A cancellation is
            // not a serving failure and is counted separately.
            const aborted =
              detail.error?.name === "AbortError" || /abort/i.test(message);
            if (!aborted) {
              // A real tile failure is visible in the browser console and in the
              // layer panel; the map stays usable.
              console.warn("TERRAMAP tile error:", message);
            }
            const slug = detail.sourceId.slice("tm-src-".length);
            const sourceType = layerFor(slug)?.source.type;
            recordTileFailure(slug, aborted, sourceType);
            if (!aborted) {
              setTileStates((current) => ({ ...current, [slug]: "error" }));
              setFailures((current) => ({
                ...current,
                [slug]: `A tile request failed: ${message}`,
              }));
            }
          }
          if (engineRef.current !== "ready") {
            updateEngine("failed");
            setEngineMessage(message);
          }
        });
      } catch (error) {
        if (cancelled) return;
        updateEngine("failed");
        setEngineMessage(
          error instanceof Error ? error.message : "The map engine could not start.",
        );
      }
    })();

    return () => {
      cancelled = true;
      appliedThemeRef.current = null;
      appliedRef.current = [];
      mapRef.current = null;
      if (map) {
        map.remove();
        map = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The style carries the theme. Replacing it removes every layer, so the
  // sync effect below runs again through styleEpoch.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || engine !== "ready") return;
    if (appliedThemeRef.current === theme) return;
    appliedThemeRef.current = theme;
    map.setStyle(emptyStyle(theme));
  }, [theme, engine]);

  const activeLayers = useMemo(
    () => (layers ?? []).filter((layer) => !removed[layer.slug]),
    [layers, removed],
  );
  const removedLayers = useMemo(
    () => (layers ?? []).filter((layer) => removed[layer.slug]),
    [layers, removed],
  );
  const specs = useMemo(
    () => buildLayerSpecs(activeLayers, runtime, theme, data),
    [activeLayers, runtime, theme, data],
  );

  useEffect(() => {
    const map = mapRef.current;
    if (!map || engine !== "ready") return;
    try {
      // Remove what this component added last time, not only the current spec:
      // a layer that was switched off has left the list.
      for (const previous of appliedRef.current) {
        if (map.getLayer(previous.layerId)) map.removeLayer(previous.layerId);
      }
      for (const previous of appliedRef.current) {
        if (map.getSource(previous.sourceId)) map.removeSource(previous.sourceId);
      }
      appliedRef.current = specs.map((spec) => ({
        layerId: spec.layerId,
        sourceId: spec.sourceId,
      }));
      for (const spec of specs) {
        if (!map.getSource(spec.sourceId)) map.addSource(spec.sourceId, spec.source);
      }
      // MapLibre draws styles in order; the selection outline always goes last.
      for (const spec of specs) {
        if (!map.getLayer(spec.layerId)) map.addLayer(spec.layer);
      }
      if (!map.getSource(SELECTION_SOURCE)) {
        map.addSource(SELECTION_SOURCE, {
          type: "geojson",
          data: { type: "FeatureCollection", features: [] },
        });
      }
      if (!map.getLayer(SELECTION_LAYER)) {
        map.addLayer({
          id: SELECTION_LAYER,
          type: "line",
          source: SELECTION_SOURCE,
          paint: { "line-color": "#f5c451", "line-width": 2.5 },
        });
      }
    } catch (error) {
      setFailures((current) => ({
        ...current,
        map: error instanceof Error ? error.message : "The layers could not be applied.",
      }));
    }
  }, [specs, engine, styleEpoch]);

  // --- feature list -------------------------------------------------------

  const selectedLayer = activeLayers.find((layer) => layer.slug === selected) ?? null;
  const vectorSelectedLayer = selectedLayer && selectedLayer.kind !== "raster" ? selectedLayer : null;

  useEffect(() => {
    if (!vectorSelectedLayer) {
      setExplorerItems([]);
      setExplorerLoading(false);
      setExplorerError(null);
      setExplorerTruncated(false);
      return;
    }
    let cancelled = false;
    setExplorerLoading(true);
    setExplorerError(null);
    api
      .layerFeatures(vectorSelectedLayer.slug, boundsRef.current, 50)
      .then((payload) => {
        if (cancelled) return;
        setExplorerItems(payload.items);
        setExplorerTruncated(payload.truncated);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setExplorerError(
          error instanceof ApiError
            ? `The feature list failed: ${error.code} (${error.status})`
            : "The feature list could not be read.",
        );
        setExplorerItems([]);
      })
      .finally(() => {
        if (!cancelled) setExplorerLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [vectorSelectedLayer, moveEpoch]);

  // --- controls -----------------------------------------------------------

  const zoomIn = useCallback(() => mapRef.current?.zoomIn(), []);
  const zoomOut = useCallback(() => mapRef.current?.zoomOut(), []);
  const resetView = useCallback(() => {
    mapRef.current?.jumpTo({ center: initialView.center, zoom: initialView.zoom });
  }, [initialView]);

  const toggle = useCallback((slug: string, visible: boolean) => {
    setRuntime((current) => ({
      ...current,
      [slug]: { ...(current[slug] ?? { opacity: 100 }), visible, opacity: current[slug]?.opacity ?? 100 },
    }));
  }, []);

  const changeOpacity = useCallback((slug: string, opacity: number) => {
    setRuntime((current) => ({
      ...current,
      [slug]: { ...(current[slug] ?? { visible: true }), opacity, visible: current[slug]?.visible ?? true },
    }));
  }, []);

  const reorder = useCallback(
    (slug: string, direction: "up" | "down") => {
      setLayers((current) => {
        if (!current) return current;
        const active = current.filter((layer) => !removed[layer.slug]);
        const rest = current.filter((layer) => removed[layer.slug]);
        return [...moveLayer(active, slug, direction), ...rest];
      });
    },
    [removed],
  );

  const removeFromWorkspace = useCallback(
    (slug: string) => {
      setRemoved((current) => ({ ...current, [slug]: true }));
      setSelected((current) => {
        if (current !== slug) return current;
        const next = (layersRef.current ?? []).find(
          (layer) => layer.slug !== slug && !removed[layer.slug] && isDrawable(layer),
        );
        return next?.slug ?? null;
      });
    },
    [removed],
  );

  const restoreToWorkspace = useCallback((slug: string) => {
    setRemoved((current) => {
      const next = { ...current };
      delete next[slug];
      return next;
    });
  }, []);

  const resetWorkspace = useCallback(() => {
    setRemoved({});
    setRuntime((current) => {
      const currentLayers = layersRef.current;
      return currentLayers ? defaultRuntime(currentLayers) : current;
    });
    setFailures({});
    setTileStates({});
    setLayers((current) => {
      const currentLayers = layersRef.current;
      return currentLayers && current ? sortLayers(currentLayers) : current;
    });
  }, []);

  const visibleLayers = useMemo(
    () => activeLayers.filter((layer) => runtime[layer.slug]?.visible !== false && isDrawable(layer)),
    [activeLayers, runtime],
  );

  function exportBounds(): number[] | null {
    if (boundsRef.current) return boundsRef.current;
    const extents = visibleLayers
      .map((layer) => layer.extent)
      .filter((extent): extent is number[] => Array.isArray(extent) && extent.length === 4);
    if (!extents.length) return null;
    return [
      Math.min(...extents.map((item) => Number(item[0]))),
      Math.min(...extents.map((item) => Number(item[1]))),
      Math.max(...extents.map((item) => Number(item[2]))),
      Math.max(...extents.map((item) => Number(item[3]))),
    ];
  }

  async function exportMap() {
    setExportError(null);
    if (!visibleLayers.length) {
      setExportError("No visible layer is available for export.");
      return;
    }
    const bbox = exportBounds();
    if (!bbox) {
      setExportError("Move the map or select a layer with a recorded extent before exporting.");
      return;
    }
    setExportBusy(true);
    try {
      const result = await api.exportMap({
        title: heading,
        layers: visibleLayers.map((layer) => layer.slug),
        bbox,
      });
      const url = URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = result.filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setExportError(
        error instanceof ApiError
          ? `${error.code}: ${error.message}`
          : "The map export could not be generated.",
      );
    } finally {
      setExportBusy(false);
    }
  }

  const layerUpdated = useCallback((updated: MapLayer) => {
    setLayers((current) =>
      current ? current.map((layer) => (layer.slug === updated.slug ? updated : layer)) : current,
    );
    setFailures((current) => {
      const next = { ...current };
      delete next[updated.slug];
      return next;
    });
    setTileStates((current) => {
      const next = { ...current };
      delete next[updated.slug];
      return next;
    });
  }, []);

  const activateTemporalObservation = useCallback(
    (datasetSlug: string, layerSlugs: string[]) => {
      const allowed = new Set(layerSlugs);
      const currentLayers = layersRef.current ?? [];
      setRuntime((current) => {
        const next = { ...current };
        for (const layer of currentLayers) {
          if (layer.dataset.slug !== datasetSlug) continue;
          const existing = next[layer.slug];
          next[layer.slug] = {
            opacity: existing?.opacity ?? 100,
            visible: allowed.has(layer.slug),
          };
        }
        return next;
      });
      setRemoved((current) => {
        if (layerSlugs.every((slug) => !current[slug])) return current;
        const next = { ...current };
        for (const slug of layerSlugs) delete next[slug];
        return next;
      });
    },
    [],
  );

  const pickFromList = useCallback(
    (item: LayerFeatureItem) => {
      if (!vectorSelectedLayer) return;
      void showFeature(vectorSelectedLayer.slug, item.feature_ref, vectorSelectedLayer.title);
    },
    [vectorSelectedLayer, showFeature],
  );

  const loading = layers === null && loadError === null;
  const empty = layers !== null && layers.length === 0;

  return (
    <div className="page map-page">
      <header className="page__header">
        <h1>{heading}</h1>
        <p className="page__lead">{lead}</p>
      </header>

      {warning ? (
        <p className="demo-warning" role="alert" data-testid="synthetic-warning">
          <strong>Synthetic data.</strong> {warning}
        </p>
      ) : null}

      <div className="map-toolbar" role="group" aria-label="Map controls">
        <Button variant="ghost" onClick={zoomIn} ariaLabel="Zoom in">
          Zoom in
        </Button>
        <Button variant="ghost" onClick={zoomOut} ariaLabel="Zoom out">
          Zoom out
        </Button>
        <Button variant="ghost" onClick={resetView} ariaLabel="Reset view to the whole world">
          Reset view
        </Button>
        <Button variant="ghost" onClick={() => void exportMap()} ariaLabel="Export visible map as SVG">
          {exportBusy ? "Exporting…" : "Export map (SVG)"}
        </Button>
        <span className="map-toolbar__spacer" />
        <span className="map-toolbar__status">
          {engine === "ready" ? (
            <Badge tone="ok">map ready</Badge>
          ) : engine === "failed" ? (
            <Badge tone="danger">map failed</Badge>
          ) : (
            <Badge tone="neutral">starting</Badge>
          )}
          <Badge tone="info">basemap: none</Badge>
        </span>
      </div>

      {exportError ? (
        <p className="note note--error" role="alert">
          {exportError}
        </p>
      ) : null}

      <div className="map-layout">
        <div className="map-main">
          <div className="map-frame">
            <div
              className="map-canvas"
              ref={containerRef}
              role="region"
              aria-label="Map canvas. Use the map buttons or the arrow keys to move."
              data-testid="map-canvas"
            />
            {engine !== "ready" ? (
              <div className="map-overlay" role="status" aria-live="polite">
                {engine === "failed" ? (
                  <>
                    <p className="state__title">The map engine did not start</p>
                    <p className="state__detail">
                      {engineMessage ?? "The browser could not create a map."} The layer list
                      still works.
                    </p>
                  </>
                ) : (
                  <p className="state__title">Starting the map engine…</p>
                )}
              </div>
            ) : null}
          </div>

          <div className="map-statusbar" aria-label="Map readout">
            <span className="map-readout">
              <span className="map-readout__label">Cursor</span>
              <span className="map-readout__value" data-testid="cursor-readout">
                {cursor ? formatCoordinate(cursor.lng, cursor.lat) : "—"}
              </span>
            </span>
            <span className="map-readout">
              <span className="map-readout__label">Zoom</span>
              <span className="map-readout__value" data-testid="zoom-readout">
                {zoom.toFixed(2)}
              </span>
            </span>
            <span className="map-readout map-readout--note">
              Scale bar: metres, bottom left. Coordinates: WGS 84 (EPSG:4326), no datum shift.
            </span>
          </div>

          {loading ? (
            <p className="state state--loading" role="status" aria-live="polite">
              Reading the layer registry…
            </p>
          ) : null}

          {loadError ? (
            <div className="state state--error" role="alert">
              <p className="state__title">The layer registry failed</p>
              <p className="state__detail">{loadError}</p>
              <Button variant="ghost" onClick={() => setReloadKey((key) => key + 1)}>
                Try again
              </Button>
            </div>
          ) : null}

          {empty ? (
            <Panel title="No map layer is published" id="map-empty-heading">
              <p className="state__detail">
                The registry is empty for this account, so the map stays blank. A layer is listed
                only when its dataset version is published and the licence allows this account to
                view it. No layer is drawn to fill the space.
              </p>
            </Panel>
          ) : null}

          {failures.map ? (
            <p className="note note--error" role="alert">
              {failures.map}
            </p>
          ) : null}
        </div>

        <aside className="map-side" aria-label="Layer controls">
          <LayerPanel
            layers={activeLayers}
            removedLayers={removedLayers}
            runtime={runtime}
            selected={selected}
            failures={failures}
            tileStates={tileStates}
            canEditRender={canEditRender}
            onSelect={setSelected}
            onToggle={toggle}
            onOpacity={changeOpacity}
            onMove={reorder}
            onRemove={removeFromWorkspace}
            onRestore={restoreToWorkspace}
            onReset={resetWorkspace}
            onLayerUpdated={layerUpdated}
          />

          <TemporalPanel
            layers={layers ?? []}
            canCreateJobs={canEditRender}
            canEditRender={canEditRender}
            onActivateObservation={activateTemporalObservation}
            onLayerUpdated={layerUpdated}
          />

          <FeatureExplorer
            layers={(layers ?? []).filter(
              (layer) => layer.renderable && layer.kind !== "raster",
            )}
            layer={vectorSelectedLayer}
            items={explorerItems}
            loading={explorerLoading}
            error={explorerError}
            truncated={explorerTruncated}
            selectedRef={inspection?.featureRef ?? null}
            onLayerChange={setSelected}
            onPick={pickFromList}
          />

          <Panel title="Feature inspector" id="feature-inspector-heading">
            {inspection ? (
              <>
                <p className="cell-sub">
                  {inspection.title} · {inspection.slug} · {inspection.featureRef}
                </p>
                {layers?.find((layer) => layer.slug === inspection.slug)?.attribution ? (
                  <p className="cell-sub">
                    {layers.find((layer) => layer.slug === inspection.slug)?.attribution}
                  </p>
                ) : null}
                {inspection.loading ? (
                  <p className="state__detail" role="status">
                    Reading the authoritative record…
                  </p>
                ) : null}
                {inspection.error ? (
                  <p className="note note--error" role="alert">
                    {inspection.error}
                  </p>
                ) : null}
                {inspection.authoritative ? (
                  <Badge tone="ok">authoritative record</Badge>
                ) : null}
                {candidates.length > 1 ? (
                  <div className="candidate-list" role="group" aria-label="Features at this point">
                    <p className="cell-sub">
                      {candidates.length} features are at this point. Choose one:
                    </p>
                    {candidates.map((candidate) => (
                      <button
                        key={`${candidate.slug}:${candidate.featureRef}`}
                        type="button"
                        className="button button--ghost button--small"
                        aria-pressed={inspection.featureRef === candidate.featureRef}
                        onClick={() =>
                          void showFeature(candidate.slug, candidate.featureRef, candidate.title)
                        }
                      >
                        {candidate.title}: {candidate.featureRef}
                      </button>
                    ))}
                  </div>
                ) : null}
                <dl className="facts facts--dense">
                  {Object.entries(inspection.properties).map(([key, value]) => (
                    <div key={key} className="fact-row">
                      <dt>{key}</dt>
                      <dd>{value === null ? "null" : String(value)}</dd>
                    </div>
                  ))}
                </dl>
                {inspection.note ? <p className="cell-sub">{inspection.note}</p> : null}
              </>
            ) : (
              <p className="state__detail">
                Select a drawn feature on the map, or a feature from the list above, to read
                its attribute values. Values come from the API, not from the browser.
              </p>
            )}
          </Panel>

          {showProvenance ? (
            <Panel title="Processing results" id="provenance-heading">
              <p className="state__detail">
                Source layers are staged files. Derived layers are outputs of a completed
                processing job, adopted into the version and validated before publication.
              </p>
              <ul className="provenance-list">
                {(layers ?? []).map((layer) => (
                  <li key={layer.slug} className="provenance-item">
                    <div className="layer-item__head">
                      <span>{layer.title}</span>
                      {layer.origin === "derived" ? (
                        <Badge tone="info">derived</Badge>
                      ) : (
                        <Badge tone="neutral">source</Badge>
                      )}
                    </div>
                    <p className="cell-sub">
                      {layer.origin === "derived"
                        ? `${layer.operation ?? "unknown operation"} · validation ${layer.validation_status ?? "not recorded"}`
                        : "staged from the raw asset"}
                      {layer.feature_count != null ? ` · ${layer.feature_count} features` : ""}
                      {layer.version ? ` · ${layer.version.label} (${layer.version.crs ?? "CRS not recorded"})` : ""}
                    </p>
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}
        </aside>
      </div>
    </div>
  );
}
