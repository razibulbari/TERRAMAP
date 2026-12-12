import { useEffect, useState } from "react";

import { Badge, Panel, Unavailable } from "../../components/ui";
import { api, ApiError, type Readiness, type VersionInfo } from "../../lib/api";
import { count } from "../../lib/format";

type Loaded = {
  version: VersionInfo | null;
  readiness: Readiness | null;
  datasets: number | null;
  regions: number | null;
  errors: string[];
};

const EMPTY: Loaded = { version: null, readiness: null, datasets: null, regions: null, errors: [] };

export function OverviewPage() {
  const [data, setData] = useState<Loaded>(EMPTY);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      const errors: string[] = [];
      const [version, readiness, datasets, regions] = await Promise.all([
        api.version().catch((error: unknown) => {
          errors.push(`version: ${describe(error)}`);
          return null;
        }),
        api.ready().catch((error: unknown) => {
          errors.push(`readiness: ${describe(error)}`);
          return null;
        }),
        api
          .datasets({ limit: 1 })
          .then((page) => page.total_estimate)
          .catch((error: unknown) => {
            errors.push(`datasets: ${describe(error)}`);
            return null;
          }),
        api
          .regions({ limit: 1 })
          .then((page) => page.total_estimate)
          .catch((error: unknown) => {
            errors.push(`regions: ${describe(error)}`);
            return null;
          }),
      ]);
      if (!cancelled) {
        setData({ version, readiness, datasets, regions, errors });
        setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const ready = data.readiness?.status === "ready";

  return (
    <div className="page">
      <header className="page__header">
        <h1>Overview</h1>
        <p className="page__lead">
          Live status of the platform and the catalogue. Every value on this page comes from the
          API. A missing value is shown as unavailable, never as zero.
        </p>
      </header>

      <div className="grid grid--two">
        <Panel title="System" id="system-heading">
          <dl className="facts">
            <dt>API</dt>
            <dd>
              {loading ? (
                "Checking…"
              ) : data.version ? (
                <Badge tone="ok">reachable</Badge>
              ) : (
                <Badge tone="danger">unreachable</Badge>
              )}
            </dd>
            <dt>Readiness</dt>
            <dd>
              {data.readiness ? (
                <Badge tone={ready ? "ok" : "warn"}>{data.readiness.status}</Badge>
              ) : (
                <Unavailable label="readiness" />
              )}
            </dd>
            <dt>Database</dt>
            <dd>{data.readiness ? (data.readiness.db ? "connected" : "not connected") : <Unavailable label="database" />}</dd>
            <dt>Storage</dt>
            <dd>
              {data.readiness
                ? `${data.readiness.storage ? "mounted" : "missing"} · byte range ${
                    data.readiness.storage_range_test ? "ok" : "failed"
                  }`
                : <Unavailable label="storage" />}
            </dd>
            <dt>Environment</dt>
            <dd>{data.version?.environment ?? <Unavailable label="environment" />}</dd>
            <dt>Build</dt>
            <dd>{data.version?.app ?? <Unavailable label="build" />}</dd>
          </dl>
        </Panel>

        <Panel title="Catalogue" id="catalogue-heading">
          <dl className="facts">
            <dt>Datasets</dt>
            <dd>{count(data.datasets)}</dd>
            <dt>Regions</dt>
            <dd>{count(data.regions)}</dd>
            <dt>Published layers</dt>
            <dd>
              <Unavailable label="layer catalogue is not implemented" />
            </dd>
            <dt>Processing jobs</dt>
            <dd>
              <Unavailable label="job queue is not implemented" />
            </dd>
          </dl>
          {data.datasets === 0 ? (
            <p className="note">
              The catalogue is empty for this account. Every seeded licence is unreviewed, so the
              licence gate hides those datasets. This is the designed default, not a fault.
            </p>
          ) : null}
        </Panel>
      </div>

      <Panel title="Scope of this build" id="scope-heading">
        <ul className="list">
          <li>No geographic dataset has been downloaded or ingested.</li>
          <li>No map layer is published, and no tile service exists.</li>
          <li>Vertical datum transformation is disabled until a PROJ grid is verified.</li>
          <li>Regions carry names only. Boundaries are not loaded.</li>
        </ul>
      </Panel>

      {data.errors.length > 0 ? (
        <Panel title="Partial failures" id="errors-heading">
          <ul className="list list--error">
            {data.errors.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </Panel>
      ) : null}
    </div>
  );
}

function describe(error: unknown): string {
  if (error instanceof ApiError) return `${error.code} (${error.status})`;
  return "unknown error";
}
