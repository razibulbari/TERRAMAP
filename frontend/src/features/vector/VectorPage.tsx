import { useCallback, useEffect, useState } from "react";

import { Badge, Button, EmptyState, ErrorState, Field, Loading, Panel } from "../../components/ui";
import { useAuth } from "../../app/AuthProvider";
import { api, ApiError, type VectorJob, type VectorOperation, type VectorSource } from "../../lib/api";

const STATUS_TONE: Record<string, "neutral" | "ok" | "warn" | "danger" | "info"> = {
  queued: "neutral",
  running: "info",
  cancelling: "warn",
  succeeded: "ok",
  failed: "danger",
  cancelled: "warn",
};

const POLL_MS = 3000;

// Staging needs `analysis:run` (analyst and above). Creating a job needs
// `job:create` (curator and above); the API refuses it for an analyst.
function canStage(roles: string[]): boolean {
  return roles.includes("curator") || roles.includes("admin") || roles.includes("analyst");
}

function canCreateJob(roles: string[]): boolean {
  return roles.includes("curator") || roles.includes("admin");
}

function shortId(id: string | null): string {
  return id ? `${id.slice(0, 8)}…` : "—";
}

export function VectorPage() {
  const { state } = useAuth();
  const roles = state.status === "authenticated" ? state.actor.roles : [];
  const mayStage = canStage(roles);
  const mayCreateJob = canCreateJob(roles);

  const [operations, setOperations] = useState<VectorOperation[]>([]);
  const [sources, setSources] = useState<VectorSource[]>([]);
  const [jobs, setJobs] = useState<VectorJob[]>([]);
  const [selected, setSelected] = useState<VectorJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [assetId, setAssetId] = useState("");
  const [layer, setLayer] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [operation, setOperation] = useState("");

  const load = useCallback(async () => {
    try {
      const [ops, src, listing] = await Promise.all([
        api.vectorOperations(),
        api.vectorSources(),
        api.vectorJobs(),
      ]);
      setOperations(ops);
      setSources(src.items);
      setJobs(listing.items);
      if (!operation && ops.length > 0 && ops[0]) setOperation(ops[0].name);
      if (!sourceId && src.items.length > 0 && src.items[0]) setSourceId(src.items[0].id);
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
  }, [operation, sourceId]);

  useEffect(() => {
    void load();
  }, [load]);

  const active = jobs.some((job) => ["queued", "running", "cancelling"].includes(job.status));
  const selectedActive = selected ? ["queued", "running", "cancelling"].includes(selected.status) : false;
  useEffect(() => {
    if (!active && !selectedActive) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, selectedActive, load]);

  async function stage(event: React.FormEvent) {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    if (!assetId.trim()) {
      setFormError("Enter the asset identifier of a vector asset.");
      return;
    }
    setBusy(true);
    try {
      const src = await api.stageVectorSource({ asset_id: assetId.trim(), layer: layer.trim() || null });
      setNotice(`Staged source ${src.id}`);
      setSourceId(src.id);
      await load();
    } catch (caught) {
      setFormError(caught instanceof ApiError ? caught.message : "Unknown error");
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    if (!sourceId) {
      setFormError("Select a staged source.");
      return;
    }
    setBusy(true);
    try {
      const job = await api.createVectorJob({ source_id: sourceId, operation, parameters: {} });
      setSelected(job);
      setNotice(`Job accepted and queued: ${job.id}`);
      await load();
    } catch (caught) {
      setFormError(caught instanceof ApiError ? caught.message : "Unknown error");
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <Loading label="Loading vector jobs" />;
  if (error) return <ErrorState message={error} onRetry={() => void load()} />;

  return (
    <div className="stack">
      {mayStage ? (
        <Panel title="Stage vector source" id="stage-source-heading">
          <form className="filters" onSubmit={(event) => void stage(event)}>
            <Field label="Source asset">
              <input value={assetId} onChange={(e) => setAssetId(e.target.value)} placeholder="asset uuid" aria-label="Source asset identifier" />
            </Field>
            <Field label="Layer" hint="Optional layer name.">
              <input value={layer} onChange={(e) => setLayer(e.target.value)} placeholder="layer" aria-label="Layer" />
            </Field>
            <div className="filters__actions">
              <Button type="submit" disabled={busy}>{busy ? "Staging…" : "Stage"}</Button>
            </div>
          </form>
        </Panel>
      ) : null}

      {mayCreateJob ? (
        <Panel title="New vector job" id="new-vector-job-heading">
          <form className="filters" onSubmit={(event) => void submit(event)}>
            <Field label="Staged source">
              <select value={sourceId} onChange={(e) => setSourceId(e.target.value)} aria-label="Staged source">
                {sources.map((src) => (
                  <option key={src.id} value={src.id}>{src.id.slice(0, 8)}… · {src.feature_count} features</option>
                ))}
              </select>
            </Field>
            <Field label="Operation">
              <select value={operation} onChange={(e) => setOperation(e.target.value)} aria-label="Vector operation">
                {operations.map((op) => (
                  <option key={op.name} value={op.name}>{op.title ?? op.name}</option>
                ))}
              </select>
            </Field>
            <div className="filters__actions">
              <Button type="submit" disabled={busy}>{busy ? "Submitting…" : "Start job"}</Button>
            </div>
          </form>
          {formError ? <p className="form-error" role="alert">{formError}</p> : null}
          {notice ? <p className="muted">{notice}</p> : null}
        </Panel>
      ) : null}

      <Panel title="Vector jobs" id="vector-jobs-heading">
        {jobs.length === 0 ? (
          <EmptyState title="No vector jobs yet" detail="A job appears here as soon as it is accepted." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Created</th>
                  <th scope="col">Operation</th>
                  <th scope="col">Status</th>
                  <th scope="col">Progress</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className={selected?.id === job.id ? "is-selected" : undefined} onClick={() => setSelected(job)}>
                    <td>
                      <button className="link" onClick={() => setSelected(job)}>{new Date(job.created_at).toLocaleString("en-GB")}</button>
                      <span className="cell-sub">{shortId(job.id)}</span>
                    </td>
                    <td>{job.operation ?? "—"}</td>
                    <td><Badge tone={STATUS_TONE[job.status] ?? "neutral"}>{job.status}</Badge></td>
                    <td>{job.progress}%</td>
                    <td>{shortId(job.source_id)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {selected ? (
        <Panel title="Job detail" id="vector-job-detail-heading">
          <p><Badge tone={STATUS_TONE[selected.status] ?? "neutral"}>{selected.status}</Badge></p>
          {selected.error ? <p className="form-error" role="alert">{selected.error.code}: {selected.error.detail}</p> : null}
          {selected.derived ? (
            <p className="muted">
              {selected.derived.feature_count ?? 0} features · {selected.derived.crs} · {selected.derived.size_bytes} bytes
            </p>
          ) : null}
        </Panel>
      ) : null}
    </div>
  );
}
