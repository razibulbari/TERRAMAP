import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import "maplibre-gl/dist/maplibre-gl.css";
import type { Map as MapLibreMap } from "maplibre-gl";

import { useTheme, type Theme } from "../../app/theme";
import { Badge, Button, Panel } from "../../components/ui";
import { api, ApiError, type MapLayer } from "../../lib/api";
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
import { LayerPanel } from "./LayerPanel";

type EngineState = "loading" | "ready" | "failed";

const EMPTY_RUNTIME: Record<string, LayerRuntime> = {};

export function MapWorkspace() {
  const { theme } = useTheme();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const appliedRef = useRef<{ layerId: string; sourceId: string }[]>([]);
  const engineRef = useRef<EngineState>("loading");
  const themeRef = useRef(theme);
  themeRef.current = theme;
  const appliedThemeRef = useRef<Theme | null>(null);

  const [engine, setEngine] = useState<EngineState>("loading");
  const [engineMessage, setEngineMessage] = useState<string | null>(null);
  const [styleEpoch, setStyleEpoch] = useState(0);

  const [layers, setLayers] = useState<MapLayer[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [runtime, setRuntime] = useState<Record<string, LayerRuntime>>(EMPTY_RUNTIME);
  const [data, setData] = useState<Record<string, unknown>>({});
  const [failures, setFailures] = useState<Record<string, string>>({});
  const [selected, setSelected] = useState<string | null>(null);

  const [cursor, setCursor] = useState<{ lng: number; lat: number } | null>(null);
  const [zoom, setZoom] = useState(DEFAULT_ZOOM);

  function updateEngine(next: EngineState) {
    engineRef.current = next;
    setEngine(next);
  }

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
  }, [reloadKey]);

  // Layer sources are fetched here, not by the map engine, so a failed source
  // is attributable to one layer and can be shown in the panel.
  useEffect(() => {
    if (!layers) return;
    let cancelled = false;
    setData({});
    setFailures({});

    for (const layer of layers) {
      const url = layer.source.url;
      if (!isDrawable(layer) || !url) continue;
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
          center: DEFAULT_CENTER,
          zoom: DEFAULT_ZOOM,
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

        map.on("mousemove", (event) => {
          setCursor({ lng: event.lngLat.lng, lat: event.lngLat.lat });
        });
        map.on("mouseout", () => setCursor(null));
        map.on("zoom", () => setZoom(map?.getZoom() ?? DEFAULT_ZOOM));

        map.on("error", (event) => {
          const detail = event as unknown as { error?: Error };
          const message = detail.error?.message ?? "The map engine reported an error.";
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

  const specs = useMemo(
    () => buildLayerSpecs(layers ?? [], runtime, theme, data),
    [layers, runtime, theme, data],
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
        if (!map.getLayer(spec.layerId)) map.addLayer(spec.layer);
      }
    } catch (error) {
      setFailures((current) => ({
        ...current,
        map: error instanceof Error ? error.message : "The layers could not be applied.",
      }));
    }
  }, [specs, engine, styleEpoch]);

  // --- controls -----------------------------------------------------------

  const zoomIn = useCallback(() => mapRef.current?.zoomIn(), []);
  const zoomOut = useCallback(() => mapRef.current?.zoomOut(), []);
  const resetView = useCallback(() => {
    mapRef.current?.jumpTo({ center: DEFAULT_CENTER, zoom: DEFAULT_ZOOM });
  }, []);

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
      setLayers((current) => (current ? moveLayer(current, slug, direction) : current));
    },
    [],
  );

  const loading = layers === null && loadError === null;
  const empty = layers !== null && layers.length === 0;

  return (
    <div className="page map-page">
      <header className="page__header">
        <h1>Map Explorer</h1>
        <p className="page__lead">
          An interactive workspace for published map layers. There is no basemap provider: the
          background is neutral and carries a coordinate grid only, so that no unlicensed tile
          service is drawn.
        </p>
      </header>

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
            layers={layers ?? []}
            runtime={runtime}
            selected={selected}
            failures={failures}
            onSelect={setSelected}
            onToggle={toggle}
            onOpacity={changeOpacity}
            onMove={reorder}
          />
        </aside>
      </div>
    </div>
  );
}
