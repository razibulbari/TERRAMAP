import { useCallback, useEffect, useState } from "react";

import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Field,
  Loading,
  Pagination,
  Panel,
} from "../../components/ui";
import { api, ApiError, type AssetSummary, type DatasetDetail, type DatasetSummary } from "../../lib/api";
import { accessLabel, dateWithPrecision, domainLabel, text } from "../../lib/format";

const PAGE_SIZE = 20;
const DOMAINS = ["", "admin", "physical", "hydrology", "environmental", "human"];
const ROUTES = ["", "open", "registration", "request", "paid", "view_only"];

export function CataloguePage() {
  const [query, setQuery] = useState("");
  const [domain, setDomain] = useState("");
  const [route, setRoute] = useState("");
  const [items, setItems] = useState<DatasetSummary[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [page, setPage] = useState(1);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const load = useCallback(
    async (cursor: string | null) => {
      setState("loading");
      try {
        const pageData = await api.datasets({
          q: query || undefined,
          domain: domain || undefined,
          access_route: route || undefined,
          limit: PAGE_SIZE,
          cursor: cursor ?? undefined,
        });
        setItems(pageData.items);
        setTotal(pageData.total_estimate);
        setNextCursor(pageData.next_cursor);
        setState("ready");
      } catch (caught) {
        setError(caught instanceof ApiError ? caught.message : "Unknown error");
        setState("error");
      }
    },
    [query, domain, route],
  );

  useEffect(() => {
    setCursors([null]);
    setPage(1);
    void load(null);
  }, [load]);

  function goNext() {
    if (!nextCursor) return;
    setCursors((current) => [...current, nextCursor]);
    setPage((current) => current + 1);
    void load(nextCursor);
  }

  function goPrevious() {
    if (page === 1) return;
    const previous = cursors[page - 2] ?? null;
    setCursors((current) => current.slice(0, -1));
    setPage((current) => current - 1);
    void load(previous);
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>Data catalogue</h1>
        <p className="page__lead">
          Datasets the licence register allows this account to see. Unreviewed licences are hidden
          by design.
        </p>
      </header>

      <Panel title="Filters" id="filters-heading">
        <div className="filters">
          <Field label="Search">
            <input
              type="search"
              value={query}
              placeholder="Title or slug"
              onChange={(event) => setQuery(event.target.value)}
            />
          </Field>
          <Field label="Domain">
            <select value={domain} onChange={(event) => setDomain(event.target.value)}>
              {DOMAINS.map((value) => (
                <option key={value || "all"} value={value}>
                  {value ? domainLabel(value) : "All domains"}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Access route">
            <select value={route} onChange={(event) => setRoute(event.target.value)}>
              {ROUTES.map((value) => (
                <option key={value || "all"} value={value}>
                  {value ? accessLabel(value) : "All routes"}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </Panel>

      <Panel
        title="Datasets"
        id="datasets-heading"
        actions={<span className="panel__meta">{total === null ? "" : `${total} visible`}</span>}
      >
        {state === "loading" ? <Loading label="Loading datasets" /> : null}
        {state === "error" ? <ErrorState message={error} onRetry={() => void load(cursors[page - 1] ?? null)} /> : null}
        {state === "ready" && items.length === 0 ? (
          <EmptyState
            title="No datasets are visible"
            detail="Either no dataset matches the filters, or every matching licence is still unreviewed. A curator must approve permissions before records appear."
          />
        ) : null}
        {state === "ready" && items.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Datasets visible to this account</caption>
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Domain</th>
                  <th scope="col">Publisher</th>
                  <th scope="col">Licence</th>
                  <th scope="col">Access</th>
                  <th scope="col">Download</th>
                  <th scope="col">Version</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr
                    key={item.slug}
                    className={selected === item.slug ? "is-selected" : undefined}
                    onClick={() => setSelected(item.slug)}
                  >
                    <td>
                      <button className="link" onClick={() => setSelected(item.slug)}>
                        {item.title}
                      </button>
                      <span className="cell-sub">{item.legacy_code ?? item.slug}</span>
                    </td>
                    <td>{domainLabel(item.domain)}</td>
                    <td>{text(item.publisher?.name)}</td>
                    <td>{text(item.license?.code)}</td>
                    <td>{accessLabel(item.access_route)}</td>
                    <td>
                      {item.availability?.downloadable ? (
                        <Badge tone="ok">available</Badge>
                      ) : (
                        <Badge tone="neutral">not permitted</Badge>
                      )}
                    </td>
                    <td>{text(item.current_version)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {state === "ready" ? (
          <Pagination
            page={page}
            hasNext={Boolean(nextCursor)}
            hasPrevious={page > 1}
            onNext={goNext}
            onPrevious={goPrevious}
            total={total}
          />
        ) : null}
      </Panel>

      {selected ? (
        <DatasetDetailPanel slug={selected} onClose={() => setSelected(null)} />
      ) : null}
    </div>
  );
}

function DatasetDetailPanel({ slug, onClose }: { slug: string; onClose: () => void }) {
  const [detail, setDetail] = useState<DatasetDetail | null>(null);
  const [assets, setAssets] = useState<AssetSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setDetail(null);
    setAssets([]);
    setError(null);
    api
      .dataset(slug)
      .then((value) => {
        if (cancelled) return;
        setDetail(value);
        const label = value.versions[0]?.label;
        if (label) {
          api
            .assets(value.slug, label)
            .then((items) => {
              if (!cancelled) setAssets(items);
            })
            .catch(() => {
              if (!cancelled) setAssets([]);
            });
        }
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "Unknown error");
      });
    return () => {
      cancelled = true;
    };
  }, [slug]);

  return (
    <Panel
      title="Dataset detail"
      id="detail-heading"
      actions={
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      }
    >
      {error ? <ErrorState message={error} /> : null}
      {!detail && !error ? <Loading label="Loading dataset" /> : null}
      {detail ? (
        <>
          <h3 className="detail__title">{detail.title}</h3>
          <p className="detail__description">{text(detail.description)}</p>

          <dl className="facts facts--dense">
            <dt>Slug</dt>
            <dd>{detail.slug}</dd>
            <dt>Mission 001 code</dt>
            <dd>{text(detail.legacy_code)}</dd>
            <dt>Publisher</dt>
            <dd>{text(detail.publisher?.name)}</dd>
            <dt>Domain</dt>
            <dd>{domainLabel(detail.domain)}</dd>
            <dt>Publication</dt>
            <dd>
              {detail.versions.length === 0 ? (
                "No published version"
              ) : (
                <>
                  {detail.versions.length} published version
                  {detail.versions.length === 1 ? "" : "s"}{" "}
                  <Badge tone="ok">published</Badge>
                </>
              )}{" "}
              <span className="muted">Draft versions are never listed to readers.</span>
            </dd>
            <dt>Access route</dt>
            <dd>
              {accessLabel(detail.access_route)}{" "}
              <span className="muted">Access route metadata does not grant download rights.</span>
            </dd>
            <dt>Licence</dt>
            <dd>
              {detail.license ? (
                <>
                  {detail.license.code} · <Badge tone={detail.license.review_status === "approved" ? "ok" : "warn"}>
                    {detail.license.review_status}
                  </Badge>
                  {detail.license.url ? (
                    <>
                      {" "}
                      <a href={detail.license.url} target="_blank" rel="noreferrer">
                        licence text
                      </a>
                    </>
                  ) : null}
                </>
              ) : (
                "Not recorded"
              )}
            </dd>
            <dt>Download</dt>
            <dd>
              {detail.availability?.downloadable ? (
                <Badge tone="ok">available</Badge>
              ) : (
                <Badge tone="neutral">not permitted</Badge>
              )}{" "}
              {!detail.availability?.downloadable ? (
                <span className="muted">
                  {detail.availability?.download_reason ??
                    "No licence permission grants public_download for this version."}
                </span>
              ) : null}
            </dd>
            <dt>Source</dt>
            <dd>
              {detail.attribution?.source_url ? (
                <a href={detail.attribution.source_url} target="_blank" rel="noreferrer">
                  {detail.attribution.source_url}
                </a>
              ) : (
                text(detail.versions[0]?.source_url ?? null)
              )}
            </dd>
            <dt>Snapshot date</dt>
            <dd>{text(detail.attribution?.snapshot_date ?? null)}</dd>
            <dt>Attribution</dt>
            <dd>{text(detail.attribution?.text ?? null)}</dd>
            <dt>Modification notice</dt>
            <dd>{text(detail.attribution?.modification_notice ?? null)}</dd>
          </dl>

          {detail.availability?.downloadable && assets.length > 0 ? (
            <>
              <h4>Assets</h4>
              <div className="table-wrap">
                <table className="table table--dense">
                  <caption className="visually-hidden">Assets of {detail.title}</caption>
                  <thead>
                    <tr>
                      <th scope="col">File</th>
                      <th scope="col">Format</th>
                      <th scope="col">Size</th>
                      <th scope="col">Download</th>
                    </tr>
                  </thead>
                  <tbody>
                    {assets.map((asset) => (
                      <tr key={asset.id}>
                        <td>{asset.filename}</td>
                        <td>{asset.format}</td>
                        <td>{asset.size_bytes}</td>
                        <td>
                          <a
                            href={api.assetDownloadUrl(asset.id, "original")}
                            download={asset.filename}
                          >
                            original
                          </a>{" "}
                          {asset.format === "GEOJSON" ? (
                            <>
                              · <a href={api.assetDownloadUrl(asset.id, "geojson")}>GeoJSON</a>
                              {" "}· <a href={api.assetDownloadUrl(asset.id, "csv")}>CSV</a>
                            </>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}

          <h4>Versions</h4>
          {detail.versions.length === 0 ? (
            <EmptyState
              title="No published version"
              detail="A version exists only after validation and publication. Nothing is published in this build."
            />
          ) : (
            <div className="table-wrap">
              <table className="table table--dense">
                <caption className="visually-hidden">Versions of {detail.title}</caption>
                <thead>
                  <tr>
                    <th scope="col">Version</th>
                    <th scope="col">Status</th>
                    <th scope="col">Observed</th>
                    <th scope="col">Published</th>
                    <th scope="col">CRS</th>
                    <th scope="col">Vertical datum</th>
                    <th scope="col">Resolution</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.versions.map((version) => (
                    <tr key={version.label}>
                      <td>{version.label}</td>
                      <td>{version.status}</td>
                      <td>{dateWithPrecision(version.observation_start, version.observation_precision)}</td>
                      <td>{dateWithPrecision(version.publication_date, version.publication_precision)}</td>
                      <td>{text(version.crs)}</td>
                      <td>{version.vertical_datum}</td>
                      <td>{text(version.resolution_text)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h4>Provenance</h4>
          <p className="note">
            Source record from Mission 001. The lineage graph, asset checksums and validation
            reports are stored in the database but are not exposed by this build.
          </p>
        </>
      ) : null}
    </Panel>
  );
}
