import { useCallback, useEffect, useState } from "react";

import { Badge, EmptyState, ErrorState, Field, Loading, Panel } from "../../components/ui";
import { api, ApiError, type Region, type RegionHierarchy } from "../../lib/api";
import { text, titleCase } from "../../lib/format";

const LEVELS = ["", "country", "division", "district", "upazila", "city_thana", "union", "ward"];

export function RegionsPage() {
  const [level, setLevel] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Region[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const page = await api.regions({
        level: level || undefined,
        q: query || undefined,
        limit: 100,
      });
      setItems(page.items);
      setState("ready");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Unknown error");
      setState("error");
    }
  }, [level, query]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="page">
      <header className="page__header">
        <h1>Regions</h1>
        <p className="page__lead">
          Reference geography. Names are seeded; boundaries are not loaded, so every region reports
          a boundary status of “none”.
        </p>
      </header>

      <Panel title="Filter" id="region-filter-heading">
        <div className="filters">
          <Field label="Search">
            <input
              type="search"
              value={query}
              placeholder="Region name"
              onChange={(event) => setQuery(event.target.value)}
            />
          </Field>
          <Field label="Level">
            <select value={level} onChange={(event) => setLevel(event.target.value)}>
              {LEVELS.map((value) => (
                <option key={value || "all"} value={value}>
                  {value ? titleCase(value) : "All levels"}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </Panel>

      <Panel title="Regions" id="regions-heading">
        {state === "loading" ? <Loading label="Loading regions" /> : null}
        {state === "error" ? <ErrorState message={error} onRetry={() => void load()} /> : null}
        {state === "ready" && items.length === 0 ? (
          <EmptyState title="No regions match" detail="Change the level or the search text." />
        ) : null}
        {state === "ready" && items.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Regions</caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Level</th>
                  <th scope="col">Boundary</th>
                  <th scope="col">Analysis CRS</th>
                </tr>
              </thead>
              <tbody>
                {items.map((region) => (
                  <tr
                    key={region.id}
                    className={selected === region.id ? "is-selected" : undefined}
                    onClick={() => setSelected(region.id)}
                  >
                    <td>
                      <button className="link" onClick={() => setSelected(region.id)}>
                        {region.name}
                      </button>
                      {region.name_local ? <span className="cell-sub">{region.name_local}</span> : null}
                    </td>
                    <td>{titleCase(region.level)}</td>
                    <td>
                      <Badge tone={region.boundary_status === "verified" ? "ok" : "warn"}>
                        {region.boundary_status}
                      </Badge>
                    </td>
                    <td>{region.analysis_srid ? `EPSG:${region.analysis_srid}` : text(null)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>

      {selected ? <HierarchyPanel id={selected} onClose={() => setSelected(null)} /> : null}
    </div>
  );
}

function HierarchyPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const [hierarchy, setHierarchy] = useState<RegionHierarchy | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setHierarchy(null);
    setError(null);
    api
      .regionHierarchy(id)
      .then((value) => {
        if (!cancelled) setHierarchy(value);
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "Unknown error");
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  return (
    <Panel
      title="Hierarchy"
      id="hierarchy-heading"
      actions={
        <button className="link" onClick={onClose}>
          Close
        </button>
      }
    >
      {error ? <ErrorState message={error} /> : null}
      {!hierarchy && !error ? <Loading label="Loading hierarchy" /> : null}
      {hierarchy ? (
        <>
          <ol className="breadcrumb" aria-label="Ancestors">
            {[...hierarchy.ancestors, hierarchy.region].map((region, index, all) => (
              <li key={region.id}>
                {region.name}
                {index < all.length - 1 ? <span aria-hidden="true"> / </span> : null}
              </li>
            ))}
          </ol>
          <h4>Children ({hierarchy.children.length})</h4>
          {hierarchy.children.length === 0 ? (
            <p className="note">This region has no child regions in the catalogue.</p>
          ) : (
            <ul className="list list--inline">
              {hierarchy.children.map((child) => (
                <li key={child.id}>
                  {child.name} <span className="muted">({titleCase(child.level)})</span>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </Panel>
  );
}
