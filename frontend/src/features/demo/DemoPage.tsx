import { useState } from "react";

import { useAuth } from "../../app/AuthProvider";
import { Badge, Panel } from "../../components/ui";
import { MapWorkspace, type MapStats } from "../map/MapWorkspace";

/**
 * The synthetic demonstration workspace.
 *
 * It reuses the Map Explorer engine and the ordinary layer registry. Every
 * layer comes from the API, where a source layer is read from PostGIS and a
 * derived layer is read from a validated job artifact. The page never invents
 * geometry and never relabels a derived output as a source.
 *
 * The delivery panel shows measured values only: counts and versions from the
 * layer response, and tile latency measured in the browser from the map engine's
 * source events. Nothing is estimated or written by hand.
 */

const TITLE = "TERRAMAP — Synthetic GIS Demonstration";
const WARNING =
  "All displayed geographic features are synthetic test data. They do not represent real-world locations, boundaries, infrastructure, or observations.";

const SCENARIO =
  "Aster Vale is a fictional 4 km × 4 km area at 20° E, 60° N, about 4 000 km west of Khulna. " +
  "Four fictional zones contain 30 parcels, two waterways and 13 observation sites. Three larger " +
  "synthetic layers — 20 000 survey points, 120 complex terrain polygons and 40 long river reaches — " +
  "are served as vector tiles from PostGIS. The layers below were staged in PostGIS, validated, " +
  "processed by real vector jobs, adopted into one draft version, validated and published. " +
  "The map draws EPSG:4326 only.";

export function DemoPage() {
  const { state } = useAuth();
  const roles = state.status === "authenticated" ? state.actor.roles : [];
  const canManage = roles.includes("curator") || roles.includes("admin") || roles.includes("analyst");
  const [stats, setStats] = useState<MapStats | null>(null);

  return (
    <div className="demo-page">
      <MapWorkspace
        heading={TITLE}
        lead={SCENARIO}
        warning={WARNING}
        defaultCenter={[20.02, 60.02]}
        defaultZoom={13.4}
        showProvenance
        onStats={setStats}
      />

      <Panel title="Delivery and performance" id="delivery-heading">
        <p className="state__detail">
          Delivery mode and feature counts come from the layer API. Tile latency is measured
          in this browser, between the map engine asking for a source and receiving it. A
          tiled layer is fetched one tile at a time; its features are not downloaded as one
          document.
        </p>
        <dl className="facts facts--dense">
          <div className="fact-row">
            <dt>Zoom</dt>
            <dd data-testid="delivery-zoom">{stats ? stats.zoom.toFixed(2) : "—"}</dd>
          </div>
        </dl>
        <ul className="provenance-list">
          <li className="provenance-item">
            <div className="layer-item__head">
              <span>Survey samples, terrain bands, river reaches</span>
              <Badge tone="info">on-demand MVT</Badge>
            </div>
            {stats && Object.keys(stats.tiles).length > 0 ? (
              <ul className="delivery-list" data-testid="delivery-tiles">
                {Object.values(stats.tiles).map((tile) => (
                  <li key={tile.slug} className="cell-sub">
                    {tile.slug}: {tile.requests} tile request{tile.requests === 1 ? "" : "s"} ·{" "}
                    {tile.lastMs === null ? "no tile yet" : `last ${tile.lastMs} ms`}
                    {tile.aborted > 0 ? ` · ${tile.aborted} cancelled by a view change` : ""}
                    {tile.errors > 0 ? ` · ${tile.errors} failed` : ` · ${tile.lastStatus}`}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="cell-sub">
                No tile request is recorded yet. Turn on a tiled layer, or zoom into the
                study area.
              </p>
            )}
          </li>
          <li className="provenance-item">
            <div className="layer-item__head">
              <span>Cache behaviour</span>
              <Badge tone="neutral">private</Badge>
            </div>
            <p className="cell-sub">
              These layers are internal-only, so every tile response is marked{" "}
              <code>private, no-store</code> and no shared cache may keep it. A public,
              immutable layer would use an ETag bound to its dataset version instead.
            </p>
          </li>
        </ul>
        <p className="cell-sub">
          The tile geometry is a clipped, quantised display copy in Web Mercator. The
          authoritative geometry stays in PostGIS in EPSG:4326 and is read through the
          feature inspector.
        </p>
      </Panel>

      <Panel title="What this demonstrates" id="demo-notes-heading">
        <div className="demo-notes">
          <div>
            <h3>Real processing</h3>
            <p className="state__detail">
              Five jobs ran in PostGIS: a 300 m geodesic buffer around observation sites, an
              intersection of parcels with zone B, a difference against zone A, a union of the
              zones, and an auditable repair of a self-intersecting ring.
            </p>
          </div>
          <div>
            <h3>Measurements</h3>
            <p className="state__detail">
              Area and length jobs report metres and square metres through PostGIS geography.
              Planar buffer and simplify stay refused on EPSG:4326, because a degree is not a
              metre.
            </p>
          </div>
          <div>
            <h3>Provenance</h3>
            <p className="state__detail">
              Each derived layer names its operation, its validation status and its feature
              count. The version record keeps the job, source checksum and output checksum.
            </p>
          </div>
        </div>
        <p className="demo-note">
          {canManage ? (
            <>
              <Badge tone="ok">signed in</Badge> You can toggle, reorder and fade every layer,
              select a feature on the map, or pick one from the feature list.
            </>
          ) : (
            <>
              <Badge tone="warn">read-only</Badge> This account can view the demonstration but
              cannot run a job.
            </>
          )}
        </p>
        <p className="state__detail">
          The demonstration licence grants internal view and internal analysis only. Public
          view, download and redistribution stay denied; nothing here is a real dataset.
        </p>
        <p className="state__detail">
          To rebuild the demonstration state, run{" "}
          <code>python -m scripts.mission016_demo</code> from <code>backend/</code>. It removes
          and recreates only the SYNTHETIC Aster Vale rows and touches no other dataset. The
          map's Reset view button restores the default extent without changing data.
        </p>
      </Panel>
    </div>
  );
}
