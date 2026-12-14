import { useCallback, useEffect, useMemo, useState } from "react";

import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Field,
  Loading,
  Panel,
} from "../../components/ui";
import { useAuth } from "../../app/AuthProvider";
import {
  api,
  ApiError,
  type ProcessingJob,
  type ProcessingOperation,
} from "../../lib/api";

const STATUS_TONE: Record<string, "neutral" | "ok" | "warn" | "danger" | "info"> = {
  queued: "neutral",
  running: "info",
  cancelling: "warn",
  succeeded: "ok",
  failed: "danger",
  cancelled: "warn",
};

const POLL_MS = 3000;

type ParameterValues = {
  bands: string;
  level: string;
  band: string;
  minimum: string;
  maximum: string;
  outside: boolean;
  column: string;
  row: string;
  width: string;
  height: string;
};

const EMPTY_PARAMETERS: ParameterValues = {
  bands: "",
  level: "0",
  band: "0",
  minimum: "",
  maximum: "",
  outside: false,
  column: "0",
  row: "0",
  width: "",
  height: "",
};

function canManage(roles: string[]): boolean {
  return roles.includes("curator") || roles.includes("admin");
}

function buildParameters(operation: string, values: ParameterValues): Record<string, unknown> {
  const parameters: Record<string, unknown> = {};
  const number = (raw: string) => (raw.trim() === "" ? undefined : Number(raw));
  if (operation === "summary_statistics") {
    const bands = values.bands
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean)
      .map(Number);
    if (bands.length > 0) parameters.bands = bands;
    if (values.level !== "") parameters.level = Number(values.level);
    return parameters;
  }
  if (operation === "masked_statistics" || operation === "range_mask") {
    parameters.band = Number(values.band || "0");
    const minimum = number(values.minimum);
    const maximum = number(values.maximum);
    if (minimum !== undefined) parameters.minimum = minimum;
    if (maximum !== undefined) parameters.maximum = maximum;
    if (values.outside) parameters.outside = true;
    if (operation === "masked_statistics" && values.level !== "") {
      parameters.level = Number(values.level);
    }
    return parameters;
  }
  parameters.column = Number(values.column || "0");
  parameters.row = Number(values.row || "0");
  parameters.width = Number(values.width);
  parameters.height = Number(values.height);
  return parameters;
}

function shortId(id: string | null): string {
  return id ? `${id.slice(0, 8)}…` : "—";
}

export function ProcessingPage() {
  const { state } = useAuth();
  const roles = state.status === "authenticated" ? state.actor.roles : [];
  const mayCreate = canManage(roles);

  const [operations, setOperations] = useState<ProcessingOperation[]>([]);
  const [jobs, setJobs] = useState<ProcessingJob[]>([]);
  const [selected, setSelected] = useState<ProcessingJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [assetId, setAssetId] = useState("");
  const [operation, setOperation] = useState("summary_statistics");
  const [backend, setBackend] = useState<"numpy" | "rust">("numpy");
  const [parameters, setParameters] = useState<ParameterValues>(EMPTY_PARAMETERS);

  const load = useCallback(async () => {
    try {
      const [catalogue, listing] = await Promise.all([
        api.processingOperations(),
        api.processingJobs(),
      ]);
      setOperations(catalogue);
      setJobs(listing.items);
      setSelected((current) => {
        if (listing.items.length === 0) return null;
        const match = current ? listing.items.find((item) => item.id === current.id) : null;
        return match ?? listing.items[0] ?? null;
      });
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const active = jobs.some((job) =>
    ["queued", "running", "cancelling"].includes(job.status),
  );
  const selectedActive = selected
    ? ["queued", "running", "cancelling"].includes(selected.status)
    : false;

  useEffect(() => {
    if (!active && !selectedActive) return;
    const timer = window.setInterval(() => {
      void load();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, selectedActive, load]);

  const currentOperation = useMemo(
    () => operations.find((item) => item.name === operation) ?? null,
    [operations, operation],
  );

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    if (!assetId.trim()) {
      setFormError("Enter the asset identifier of a raster asset you may analyse.");
      return;
    }
    setBusy(true);
    try {
      const job = await api.createProcessingJob({
        asset_id: assetId.trim(),
        operation,
        parameters: buildParameters(operation, parameters),
        backend,
      });
      setSelected(job);
      setNotice(`Job accepted and queued: ${job.id}`);
      await load();
    } catch (caught) {
      setFormError(caught instanceof ApiError ? caught.message : "Unknown error");
    } finally {
      setBusy(false);
    }
  }

  async function cancel(job: ProcessingJob) {
    setFormError(null);
    setNotice(null);
    try {
      const updated = await api.cancelProcessingJob(job.id);
      setSelected(updated);
      setNotice(
        updated.status === "cancelled"
          ? "Job cancelled before it started."
          : "Cancellation requested. The worker stops at the next window boundary.",
      );
      await load();
    } catch (caught) {
      setFormError(caught instanceof ApiError ? caught.message : "Unknown error");
    }
  }

  if (loading) return <Loading label="Loading processing jobs" />;
  if (error) return <ErrorState message={error} onRetry={() => void load()} />;

  return (
    <div className="stack">
      {mayCreate ? (
        <Panel title="New processing job" id="new-job-heading">
          <form className="filters" onSubmit={(event) => void submit(event)}>
            <Field label="Source asset" hint="UUID of an eligible raster asset in the catalogue.">
              <input
                value={assetId}
                onChange={(event) => setAssetId(event.target.value)}
                placeholder="00000000-0000-0000-0000-000000000000"
                aria-label="Source asset identifier"
              />
            </Field>
            <Field label="Operation">
              <select
                value={operation}
                onChange={(event) => setOperation(event.target.value)}
                aria-label="Processing operation"
              >
                {operations.map((item) => (
                  <option key={item.name} value={item.name}>
                    {item.title}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Numerical backend" hint="NumPy is the default. Rust is opt-in.">
              <select
                value={backend}
                onChange={(event) => setBackend(event.target.value as "numpy" | "rust")}
                aria-label="Numerical backend"
              >
                <option value="numpy">NumPy (default)</option>
                <option value="rust">Rust (opt-in)</option>
              </select>
            </Field>

            {operation === "summary_statistics" ? (
              <>
                <Field label="Bands" hint="Optional comma-separated band indexes; empty means all.">
                  <input
                    value={parameters.bands}
                    onChange={(event) => setParameters({ ...parameters, bands: event.target.value })}
                    placeholder="0, 1"
                    aria-label="Bands"
                  />
                </Field>
                <Field label="Overview level">
                  <input
                    type="number"
                    min={0}
                    value={parameters.level}
                    onChange={(event) => setParameters({ ...parameters, level: event.target.value })}
                    aria-label="Overview level"
                  />
                </Field>
              </>
            ) : null}

            {operation === "masked_statistics" || operation === "range_mask" ? (
              <>
                <Field label="Band">
                  <input
                    type="number"
                    min={0}
                    value={parameters.band}
                    onChange={(event) => setParameters({ ...parameters, band: event.target.value })}
                    aria-label="Band"
                  />
                </Field>
                <Field label="Minimum" hint="Inclusive; leave empty for no lower bound.">
                  <input
                    value={parameters.minimum}
                    onChange={(event) => setParameters({ ...parameters, minimum: event.target.value })}
                    aria-label="Minimum"
                  />
                </Field>
                <Field label="Maximum" hint="Inclusive; leave empty for no upper bound.">
                  <input
                    value={parameters.maximum}
                    onChange={(event) => setParameters({ ...parameters, maximum: event.target.value })}
                    aria-label="Maximum"
                  />
                </Field>
                <label className="field">
                  <span className="field__label">Selection</span>
                  <span>
                    <input
                      type="checkbox"
                      checked={parameters.outside}
                      onChange={(event) =>
                        setParameters({ ...parameters, outside: event.target.checked })
                      }
                    />{" "}
                    Select values outside the range
                  </span>
                </label>
              </>
            ) : null}

            {operation === "window_extract" ? (
              <>
                <Field label="Column">
                  <input
                    type="number"
                    min={0}
                    value={parameters.column}
                    onChange={(event) => setParameters({ ...parameters, column: event.target.value })}
                    aria-label="Window column"
                  />
                </Field>
                <Field label="Row">
                  <input
                    type="number"
                    min={0}
                    value={parameters.row}
                    onChange={(event) => setParameters({ ...parameters, row: event.target.value })}
                    aria-label="Window row"
                  />
                </Field>
                <Field label="Width">
                  <input
                    type="number"
                    min={1}
                    value={parameters.width}
                    onChange={(event) => setParameters({ ...parameters, width: event.target.value })}
                    aria-label="Window width"
                  />
                </Field>
                <Field label="Height">
                  <input
                    type="number"
                    min={1}
                    value={parameters.height}
                    onChange={(event) => setParameters({ ...parameters, height: event.target.value })}
                    aria-label="Window height"
                  />
                </Field>
              </>
            ) : null}

            <div className="filters__actions">
              <Button type="submit" disabled={busy}>
                {busy ? "Submitting…" : "Start job"}
              </Button>
            </div>
          </form>
          {formError ? (
            <p className="form-error" role="alert">
              {formError}
            </p>
          ) : null}
          {notice ? <p className="muted">{notice}</p> : null}
          {currentOperation ? (
            <ul className="muted">
              <li>{currentOperation.description}</li>
              <li>NoData: {currentOperation.nodata}</li>
              <li>CRS: {currentOperation.crs}</li>
              <li>Precision: {currentOperation.precision}</li>
            </ul>
          ) : null}
        </Panel>
      ) : null}

      <Panel title="Jobs" id="jobs-heading">
        {jobs.length === 0 ? (
          <EmptyState
            title="No processing jobs yet"
            detail="A job appears here as soon as it is accepted, with its real state from the API."
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <caption className="visually-hidden">Processing jobs you may see</caption>
              <thead>
                <tr>
                  <th scope="col">Created</th>
                  <th scope="col">Operation</th>
                  <th scope="col">Status</th>
                  <th scope="col">Progress</th>
                  <th scope="col">Backend</th>
                  <th scope="col">Asset</th>
                  <th scope="col">Attempts</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr
                    key={job.id}
                    className={selected?.id === job.id ? "is-selected" : undefined}
                    onClick={() => setSelected(job)}
                  >
                    <td>
                      <button className="link" onClick={() => setSelected(job)}>
                        {new Date(job.created_at).toLocaleString("en-GB")}
                      </button>
                      <span className="cell-sub">{shortId(job.id)}</span>
                    </td>
                    <td>{job.operation ?? "—"}</td>
                    <td>
                      <Badge tone={STATUS_TONE[job.status] ?? "neutral"}>{job.status}</Badge>
                    </td>
                    <td>{job.progress}%</td>
                    <td>{job.backend}</td>
                    <td>{shortId(job.asset_id)}</td>
                    <td>
                      {job.attempts}/{job.max_attempts}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {selected ? (
        <JobDetail
          job={selected}
          canCancel={mayCreate && selected.can_cancel}
          onCancel={() => void cancel(selected)}
        />
      ) : null}
    </div>
  );
}

function JobDetail({
  job,
  canCancel,
  onCancel,
}: {
  job: ProcessingJob;
  canCancel: boolean;
  onCancel: () => void;
}) {
  const statistics = (job.result?.bands ?? []) as {
    band: number;
    total: number;
    valid: number;
    nodata: number;
    minimum: number | null;
    maximum: number | null;
    mean: number | null;
    stddev: number | null;
  }[];

  return (
    <Panel
      title="Job detail"
      id="job-detail-heading"
      actions={canCancel ? <Button variant="ghost" onClick={onCancel}>Cancel job</Button> : undefined}
    >
      <p>
        <Badge tone={STATUS_TONE[job.status] ?? "neutral"}>{job.status}</Badge>{" "}
        <span className="muted">
          {job.progress}% · attempt {job.attempts} of {job.max_attempts} · {job.backend}
        </span>
      </p>
      <p className="muted">
        Created {new Date(job.created_at).toLocaleString("en-GB")}
        {job.finished_at ? ` · finished ${new Date(job.finished_at).toLocaleString("en-GB")}` : ""}
        {job.cancel_requested_at
          ? ` · cancellation requested ${new Date(job.cancel_requested_at).toLocaleString("en-GB")}`
          : ""}
      </p>
      {job.error ? (
        <p className="form-error" role="alert">
          {job.error.code}: {job.error.detail}
        </p>
      ) : null}

      <h3>Parameters</h3>
      <pre className="cell-sub">{JSON.stringify(job.parameters, null, 2)}</pre>

      {statistics.length > 0 ? (
        <>
          <h3>Statistics</h3>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Band</th>
                  <th scope="col">Valid</th>
                  <th scope="col">NoData</th>
                  <th scope="col">Minimum</th>
                  <th scope="col">Maximum</th>
                  <th scope="col">Mean</th>
                  <th scope="col">Std. dev.</th>
                </tr>
              </thead>
              <tbody>
                {statistics.map((band) => (
                  <tr key={band.band}>
                    <td>{band.band}</td>
                    <td>{band.valid.toLocaleString("en-GB")}</td>
                    <td>{band.nodata.toLocaleString("en-GB")}</td>
                    <td>{band.minimum ?? "—"}</td>
                    <td>{band.maximum ?? "—"}</td>
                    <td>{band.mean?.toFixed(4) ?? "—"}</td>
                    <td>{band.stddev?.toFixed(4) ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}

      {job.derived ? (
        <>
          <h3>Derived output</h3>
          <p className="muted">
            Unpublished draft. It is not an asset and grants no permission from its source.
          </p>
          <dl className="stack">
            <div>
              <dt>Operation</dt>
              <dd>
                {job.derived.operation} {job.derived.operation_version}
              </dd>
            </div>
            <div>
              <dt>Size</dt>
              <dd>
                {job.derived.width} × {job.derived.height} px, {job.derived.bands} band(s),{" "}
                {job.derived.dtype}, {job.derived.crs}, NoData {job.derived.nodata ?? "none"}
              </dd>
            </div>
            <div>
              <dt>Bytes</dt>
              <dd>{job.derived.size_bytes.toLocaleString("en-GB")}</dd>
            </div>
            <div>
              <dt>SHA-256</dt>
              <dd className="cell-sub">{job.derived.sha256}</dd>
            </div>
            <div>
              <dt>Validation</dt>
              <dd>{job.derived.validation_passed ? "passed on read-back" : "not passed"}</dd>
            </div>
          </dl>
        </>
      ) : null}
    </Panel>
  );
}
