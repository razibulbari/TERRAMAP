import { Badge, Panel } from "../../components/ui";
import type { LayerFeatureItem, MapLayer } from "../../lib/api";

/**
 * The non-map way to find and select a feature.
 *
 * A keyboard or screen-reader user can pick a layer, read a bounded list of the
 * features in the current view and select one. The list comes from the API, so
 * it is the same record the map draws and the same record the inspector reads.
 */

type Props = {
  layers: MapLayer[];
  layer: MapLayer | null;
  items: LayerFeatureItem[];
  loading: boolean;
  error: string | null;
  truncated: boolean;
  selectedRef: string | null;
  onLayerChange: (slug: string) => void;
  onPick: (item: LayerFeatureItem) => void;
};

export function FeatureExplorer({
  layers,
  layer,
  items,
  loading,
  error,
  truncated,
  selectedRef,
  onLayerChange,
  onPick,
}: Props) {
  const options = layers.filter((item) => item.source.type !== "cog");

  return (
    <Panel title="Feature list" id="feature-list-heading">
      <p className="state__detail">
        A text alternative to clicking the map. The list holds the features of the
        selected layer inside the current view, read from the API.
      </p>
      <label className="field">
        <span>Layer</span>
        <select
          value={layer?.slug ?? ""}
          onChange={(event) => onLayerChange(event.target.value)}
          aria-label="Layer to list features from"
        >
          {options.length === 0 ? <option value="">No layer available</option> : null}
          {options.map((item) => (
            <option key={item.slug} value={item.slug}>
              {item.title}
            </option>
          ))}
        </select>
      </label>

      {loading ? (
        <p className="state__detail" role="status">
          Reading features…
        </p>
      ) : null}
      {error ? (
        <p className="note note--error" role="alert">
          {error}
        </p>
      ) : null}

      {!loading && !error && items.length === 0 ? (
        <p className="state__detail">
          No feature of this layer is inside the current view. Pan or zoom the map, or
          choose another layer.
        </p>
      ) : null}

      {items.length > 0 ? (
        <>
          <ul className="feature-list" aria-label="Features in the current view">
            {items.map((item) => (
              <li key={item.feature_ref}>
                <button
                  type="button"
                  className="feature-list__item"
                  aria-pressed={selectedRef === item.feature_ref}
                  onClick={() => onPick(item)}
                >
                  <span className="feature-list__ref">{item.feature_ref}</span>
                  <span className="feature-list__summary">
                    {summarise(item.properties)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p className="cell-sub">
            {items.length} shown
            {truncated ? " · more features are outside this list" : " · all in view"}
            {layer?.source.type === "mvt" ? " · served as vector tiles" : ""}
          </p>
        </>
      ) : null}

      {layer?.source.type === "mvt" ? (
        <p className="cell-sub">
          <Badge tone="info">vector tiles</Badge> The tile is a display copy. The
          inspector reads the authoritative record from PostGIS.
        </p>
      ) : null}
    </Panel>
  );
}

function summarise(properties: Record<string, unknown>): string {
  const entries = Object.entries(properties)
    .filter(([, value]) => value !== null && value !== undefined)
    .slice(0, 2)
    .map(([key, value]) => `${key}: ${String(value)}`);
  return entries.length ? entries.join(" · ") : "no attribute values";
}
