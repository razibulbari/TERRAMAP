import { Badge, Panel, Unavailable } from "../../components/ui";
import type { MapLayer } from "../../lib/api";
import {
  isDrawable,
  panelOrder,
  reasonText,
  type LayerRuntime,
} from "../../lib/map/layers";

type Props = {
  layers: MapLayer[];
  runtime: Record<string, LayerRuntime>;
  selected: string | null;
  failures: Record<string, string>;
  onSelect: (slug: string) => void;
  onToggle: (slug: string, visible: boolean) => void;
  onOpacity: (slug: string, opacity: number) => void;
  onMove: (slug: string, direction: "up" | "down") => void;
};

export function LayerPanel({
  layers,
  runtime,
  selected,
  failures,
  onSelect,
  onToggle,
  onOpacity,
  onMove,
}: Props) {
  const ordered = panelOrder(layers);
  const selectedLayer = ordered.find((layer) => layer.slug === selected) ?? null;

  return (
    <div className="stack">
      <Panel title="Map layers" id="layers-heading">
        {ordered.length === 0 ? (
          <p className="state__detail">
            No published layer is visible to this account. A layer appears only when a curator
            publishes its dataset version and the licence allows this account to view it.
          </p>
        ) : (
          <ol className="layer-list">
            {ordered.map((layer, index) => {
              const state = runtime[layer.slug] ?? { visible: false, opacity: 100 };
              const drawable = isDrawable(layer);
              const failure = failures[layer.slug];
              return (
                <li
                  key={layer.slug}
                  className={`layer-item${selected === layer.slug ? " is-selected" : ""}`}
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
                    {layer.renderable ? (
                      <Badge tone="ok">renderable</Badge>
                    ) : (
                      <Badge tone="warn">not renderable</Badge>
                    )}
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
      </Panel>

      <Panel title="Legend" id="legend-heading">
        {selectedLayer?.legend?.entries?.length ? (
          <ul className="legend">
            {selectedLayer.legend.entries.map((entry) => (
              <li key={entry.label}>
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

function LayerMetadata({ layer }: { layer: MapLayer }) {
  return (
    <dl className="facts facts--dense">
      <dt>Layer</dt>
      <dd>{layer.slug}</dd>
      <dt>Dataset</dt>
      <dd>
        {layer.dataset.title}
        <span className="cell-sub">{layer.dataset.slug}</span>
      </dd>
      <dt>Version</dt>
      <dd>{layer.version ? layer.version.label : <Unavailable label="version" />}</dd>
      <dt>Spatial reference</dt>
      <dd>{layer.version?.crs ?? <Unavailable label="CRS" />}</dd>
      <dt>Extent</dt>
      <dd>
        {layer.extent
          ? layer.extent.map((value) => value.toFixed(3)).join(", ")
          : <Unavailable label="extent" />}
        {layer.extent_source ? <span className="cell-sub">{layer.extent_source}</span> : null}
      </dd>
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
      <dt>Licence</dt>
      <dd>{layer.dataset.licence ? layer.dataset.licence.code : "Not recorded"}</dd>
      <dt>Attribution</dt>
      <dd>{layer.attribution ?? "Not recorded"}</dd>
    </dl>
  );
}
