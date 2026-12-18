import { Badge, Button, Panel, Unavailable } from "../../components/ui";
import type { MapLayer } from "../../lib/api";
import {
  isDrawable,
  panelOrder,
  reasonText,
  type LayerRuntime,
} from "../../lib/map/layers";
import { RasterRenderControls } from "./RasterRenderControls";

type TileState = "pending" | "ok" | "error";

type Props = {
  layers: MapLayer[];
  removedLayers: MapLayer[];
  runtime: Record<string, LayerRuntime>;
  selected: string | null;
  failures: Record<string, string>;
  tileStates: Record<string, TileState>;
  canEditRender: boolean;
  onSelect: (slug: string) => void;
  onToggle: (slug: string, visible: boolean) => void;
  onOpacity: (slug: string, opacity: number) => void;
  onMove: (slug: string, direction: "up" | "down") => void;
  onRemove: (slug: string) => void;
  onRestore: (slug: string) => void;
  onReset: () => void;
  onLayerUpdated: (layer: MapLayer) => void;
};

export function LayerPanel({
  layers,
  removedLayers,
  runtime,
  selected,
  failures,
  tileStates,
  canEditRender,
  onSelect,
  onToggle,
  onOpacity,
  onMove,
  onRemove,
  onRestore,
  onReset,
  onLayerUpdated,
}: Props) {
  const ordered = panelOrder(layers);
  const selectedLayer = ordered.find((layer) => layer.slug === selected) ?? null;

  return (
    <div className="stack">
      <Panel
        title="Map layers"
        id="layers-heading"
        actions={
          ordered.length > 0 || removedLayers.length > 0 ? (
            <Button variant="ghost" onClick={onReset} ariaLabel="Reset layers: visibility, opacity, order and removed layers">
              Reset layers
            </Button>
          ) : null
        }
      >
        {ordered.length === 0 ? (
          <p className="state__detail">
            {removedLayers.length > 0
              ? "Every layer was removed from the workspace. Restore one below or reset the layer state."
              : "No published layer is visible to this account. A layer appears only when a curator publishes its dataset version and the licence allows this account to view it."}
          </p>
        ) : (
          <ol className="layer-list">
            {ordered.map((layer, index) => {
              const state = runtime[layer.slug] ?? { visible: false, opacity: 100 };
              const drawable = isDrawable(layer);
              const failure = failures[layer.slug];
              const tileState = tileStates[layer.slug];
              const isRaster = layer.kind === "raster";
              return (
                <li
                  key={layer.slug}
                  className={`layer-item${selected === layer.slug ? " is-selected" : ""}`}
                  data-testid={`layer-item-${layer.slug}`}
                >
                  <div className="layer-item__head">
                    <label className="layer-item__toggle">
                      <input
                        type="checkbox"
                        checked={state.visible}
                        disabled={!drawable}
                        onChange={(event) => onToggle(layer.slug, event.target.checked)}
                      />
                      <span>{layer.title}</span>
                    </label>
                    <span className="layer-item__order" aria-hidden="true">
                      {index + 1}
                    </span>
                  </div>

                  <div className="layer-item__meta">
                    {layer.synthetic ? <Badge tone="warn">synthetic</Badge> : null}
                    <Badge tone="neutral">{layer.source.type}</Badge>
                    {isRaster ? <Badge tone="info">raster</Badge> : null}
                    {layer.renderable ? (
                      <Badge tone="ok">renderable</Badge>
                    ) : (
                      <Badge tone="warn">not renderable</Badge>
                    )}
                    {tileState === "pending" ? <Badge tone="neutral">loading tiles</Badge> : null}
                    {tileState === "error" ? <Badge tone="danger">tile error</Badge> : null}
                    {failure ? <Badge tone="danger">load failed</Badge> : null}
                  </div>

                  {!layer.renderable ? (
                    <p className="layer-item__note">{reasonText(layer.unavailable_reason)}</p>
                  ) : null}
                  {failure ? (
                    <p className="layer-item__note layer-item__note--error">{failure}</p>
                  ) : null}

                  <div className="layer-item__controls">
                    <div className="layer-item__buttons">
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        onClick={() => onMove(layer.slug, "up")}
                        disabled={index === 0}
                        aria-label={`Move ${layer.title} up`}
                      >
                        Up
                      </button>
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        onClick={() => onMove(layer.slug, "down")}
                        disabled={index === ordered.length - 1}
                        aria-label={`Move ${layer.title} down`}
                      >
                        Down
                      </button>
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        onClick={() => onSelect(layer.slug)}
                        aria-pressed={selected === layer.slug}
                        aria-label={`Details for ${layer.title}`}
                      >
                        Details
                      </button>
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        onClick={() => onRemove(layer.slug)}
                        aria-label={`Remove ${layer.title} from the workspace`}
                      >
                        Remove
                      </button>
                    </div>

                    <label className="layer-item__opacity">
                      <span>Opacity</span>
                      <input
                        type="range"
                        min={0}
                        max={100}
                        step={5}
                        value={state.opacity}
                        disabled={!drawable}
                        aria-label={`Opacity for ${layer.title}`}
                        onChange={(event) => onOpacity(layer.slug, Number(event.target.value))}
                      />
                      <span className="layer-item__opacity-value">{state.opacity}%</span>
                    </label>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
        {removedLayers.length > 0 ? (
          <div className="removed-layers" aria-label="Removed layers">
            <p className="field__label">Removed from this workspace</p>
            <ul className="removed-layers__list">
              {removedLayers.map((layer) => (
                <li key={layer.slug} className="removed-layers__item">
                  <span>{layer.title}</span>
                  <Button
                    variant="ghost"
                    ariaLabel={`Restore ${layer.title} to the workspace`}
                    onClick={() => onRestore(layer.slug)}
                  >
                    Restore
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Panel>

      <Panel title="Layer metadata" id="layer-meta-heading">
        {selectedLayer ? (
          <LayerMetadata layer={selectedLayer} />
        ) : (
          <p className="state__detail">
            {ordered.length === 0
              ? "There is no layer to describe."
              : "Select Details on a layer to read its record."}
          </p>
        )}
        {selectedLayer && selectedLayer.kind === "raster" ? (
          <RasterRenderControls
            layer={selectedLayer}
            canEdit={canEditRender}
            onUpdated={onLayerUpdated}
          />
        ) : null}
      </Panel>

      <Panel title="Legend" id="legend-heading">
        {selectedLayer?.legend?.entries?.length ? (
          <ul className="legend">
            {selectedLayer.legend.entries.map((entry) => (
              <li key={`${entry.label}-${entry.color}`}>
                <span
                  className="legend__swatch"
                  style={{ background: entry.color }}
                  aria-hidden="true"
                />
                {entry.label}
              </li>
            ))}
          </ul>
        ) : (
          <p className="state__detail">
            {selectedLayer
              ? "No legend is recorded for this layer."
              : "Select a layer to read its legend."}
          </p>
        )}
      </Panel>
    </div>
  );
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  return value;
}

function formatObservation(layer: MapLayer): string {
  const start = layer.version?.observation_start;
  const end = layer.version?.observation_end;
  if (!start && !end) return "Not recorded";
  if (start && end && start !== end) return `${start} to ${end}`;
  return start ?? end ?? "Not recorded";
}

function LayerMetadata({ layer }: { layer: MapLayer }) {
  const raster = layer.raster;
  return (
    <dl className="facts facts--dense">
      <dt>Layer</dt>
      <dd>{layer.slug}</dd>
      <dt>Title</dt>
      <dd>{layer.title}</dd>
      <dt>Dataset</dt>
      <dd>
        {layer.dataset.title}
        <span className="cell-sub">{layer.dataset.slug}</span>
      </dd>
      <dt>Version</dt>
      <dd>{layer.version ? layer.version.label : <Unavailable label="version" />}</dd>
      <dt>Observation date</dt>
      <dd>{formatObservation(layer)}</dd>
      <dt>Publication date</dt>
      <dd>{formatDate(layer.version?.publication_date)}</dd>
      <dt>Spatial reference</dt>
      <dd>{raster?.crs ?? layer.version?.crs ?? <Unavailable label="CRS" />}</dd>
      <dt>Extent</dt>
      <dd>
        {layer.extent
          ? layer.extent.map((value) => value.toFixed(3)).join(", ")
          : <Unavailable label="extent" />}
        {layer.extent_source ? <span className="cell-sub">{layer.extent_source}</span> : null}
      </dd>
      {raster ? (
        <>
          <dt>Raster size</dt>
          <dd>
            {raster.width} × {raster.height} pixels
          </dd>
          <dt>Raster resolution</dt>
          <dd>
            {raster.resolution_x} × {raster.resolution_y} source units
            {layer.version?.resolution_text ? (
              <span className="cell-sub">{layer.version.resolution_text}</span>
            ) : null}
          </dd>
          <dt>Bands</dt>
          <dd>{raster.bands}</dd>
          <dt>Data type</dt>
          <dd>{raster.dtype}</dd>
          <dt>NoData</dt>
          <dd>{raster.nodata === null ? "Not declared" : String(raster.nodata)}</dd>
          <dt>Provenance</dt>
          <dd>
            {raster.source_role === "derived" || layer.origin === "derived" ? (
              <>
                derived
                {raster.derived?.operation || layer.operation
                  ? ` · ${raster.derived?.operation ?? layer.operation}`
                  : ""}
                {raster.derived?.operation_version
                  ? ` v${raster.derived.operation_version}`
                  : ""}
                <span className="cell-sub">
                  validation{" "}
                  {raster.derived?.validation_passed || layer.validation_status === "passed"
                    ? "passed"
                    : "not passed"}
                  {raster.derived?.job_id ? ` · job ${raster.derived.job_id}` : ""}
                </span>
              </>
            ) : (
              <>source asset{layer.asset_format ? ` · ${layer.asset_format}` : ""}</>
            )}
          </dd>
        </>
      ) : null}
      <dt>Source type</dt>
      <dd>{layer.source.type}</dd>
      <dt>Tile mode</dt>
      <dd>
        {layer.tile.mode}
        {layer.tile.format ? ` · ${layer.tile.format}` : ""}
      </dd>
      <dt>Zoom range</dt>
      <dd>
        {layer.tile.min_zoom}–{layer.tile.max_zoom}
      </dd>
      {layer.render ? (
        <>
          <dt>Render configuration</dt>
          <dd>
            {layer.render.config.mode} · v{layer.render.config_version}
            <span className="cell-sub">
              key {layer.render.key} · resampling{" "}
              {layer.render.config.mode === "categorical"
                ? "nearest"
                : layer.render.config.resampling ?? "nearest"}
            </span>
          </dd>
        </>
      ) : null}
      <dt>Licence</dt>
      <dd>{layer.dataset.licence ? layer.dataset.licence.code : "Not recorded"}</dd>
      <dt>Attribution</dt>
      <dd>{layer.attribution ?? "Not recorded"}</dd>
      {layer.asset_sha256 ? (
        <>
          <dt>Asset SHA-256</dt>
          <dd>
            <code className="hash">{layer.asset_sha256}</code>
          </dd>
        </>
      ) : null}
    </dl>
  );
}
