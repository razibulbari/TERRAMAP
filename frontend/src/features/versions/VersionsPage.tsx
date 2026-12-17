import { useCallback, useEffect, useState } from "react";

import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Field,
  Loading,
  Panel,
} from "../../components/ui";
import {
  api,
  ApiError,
  type CuratorDataset,
  type VersionDetail,
} from "../../lib/api";

function statusTone(status: string): "ok" | "warn" | "danger" | "info" | "neutral" {
  if (status === "published") return "ok";
  if (status === "validated") return "info";
  if (status === "rejected") return "danger";
  if (status === "draft" || status === "validating") return "warn";
  return "neutral";
}

function verdictTone(verdict: string): "ok" | "warn" | "danger" | "info" | "neutral" {
  if (verdict === "valid") return "ok";
  if (verdict === "valid_with_warnings") return "warn";
  if (verdict === "invalid") return "danger";
  if (verdict === "unsupported" || verdict === "unable_to_verify") return "danger";
  return "neutral";
}

function short(value: string | null | undefined, length = 12): string {
  return value ? `${value.slice(0, length)}…` : "—";
}

export function VersionsPage() {
  const [datasets, setDatasets] = useState<CuratorDataset[]>([]);
  const [slug, setSlug] = useState("");
  const [versionId, setVersionId] = useState("");
  const [detail, setDetail] = useState<VersionDetail | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [detailState, setDetailState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const [label, setLabel] = useState("");
  const [crs, setCrs] = useState("EPSG:32646");
  const [verticalDatum, setVerticalDatum] = useState("EGM96");
  const [accessRoute, setAccessRoute] = useState("open");
  const [supersedes, setSupersedes] = useState("");
  const [productId, setProductId] = useState("");
  const [adoptionNote, setAdoptionNote] = useState("");

  const loadDatasets = useCallback(async (preferredSlug?: string) => {
    const rows = await api.curatorDatasets();
    setDatasets(rows);
    const nextSlug = preferredSlug || slug || rows[0]?.slug || "";
    setSlug(nextSlug);
    const dataset = rows.find((item) => item.slug === nextSlug);
    const nextVersion = dataset?.versions.at(-1)?.id || "";
    setVersionId((current) => {
      if (dataset?.versions.some((item) => item.id === current)) return current;
      return nextVersion;
    });
  }, [slug]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        await loadDatasets();
        if (active) setState("ready");
      } catch (caught) {
        if (!active) return;
        setError(caught instanceof ApiError ? caught.message : "Unknown error");
        setState("error");
      }
    })();
    return () => {
      active = false;
    };
    // The first load only; later changes call loadDatasets directly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadDetail = useCallback(async (id: string) => {
    if (!id) {
      setDetail(null);
      setDetailState("idle");
      return;
    }
    setDetailState("loading");
    try {
      setDetail(await api.versionDetail(id));
      setDetailState("ready");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Unknown error");
      setDetailState("error");
    }
  }, []);

  useEffect(() => {
    void loadDetail(versionId);
  }, [versionId, loadDetail]);

  function selectDataset(nextSlug: string) {
    setSlug(nextSlug);
    const dataset = datasets.find((item) => item.slug === nextSlug);
    setVersionId(dataset?.versions.at(-1)?.id || "");
    setNotice("");
  }

  async function run(key: string, work: () => Promise<string>) {
    setBusy(key);
    setNotice("");
    setError("");
    try {
      const message = await work();
      setNotice(message);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Unknown error");
      setDetailState("error");
    } finally {
      setBusy(null);
    }
  }

  async function createVersion() {
    if (!slug || label.trim() === "") return;
    await run("create", async () => {
      const created = await api.createVersion(slug, {
        label: label.trim(),
        crs: crs.trim() || null,
        vertical_datum: verticalDatum,
        access_route: accessRoute,
        supersedes: supersedes || null,
      });
      setLabel("");
      setSupersedes("");
      await loadDatasets(slug);
      setVersionId(created.id);
      setDetail(created);
      setDetailState("ready");
      return `Draft version ${created.label} created. No permission was granted.`;
    });
  }

  async function adopt() {
    if (!versionId || productId.trim() === "") return;
    await run("adopt", async () => {
      const result = await api.adoptProduct(versionId, productId.trim(), adoptionNote || null);
      await loadDetail(versionId);
      return result.already_adopted
        ? "This product is already adopted into this version; the existing asset is shown."
        : `Adopted as a derived asset (${result.verdict}). The version is a draft again and must be revalidated.`;
    });
  }

  async function validate() {
    if (!versionId) return;
    await run("validate", async () => {
      const result = await api.validateVersionById(versionId);
      await loadDatasets(slug);
      await loadDetail(versionId);
      return result.passed
        ? `Validation passed (${result.status}); ${result.findings.filter((item) => !item.passed).length} warning(s).`
        : `Validation blocked publication: ${result.blocking_failures} blocking finding(s).`;
    });
  }

  const dataset = datasets.find((item) => item.slug === slug) ?? null;

  if (state === "loading") return <Loading label="Loading dataset versions" />;
  if (state === "error") return <ErrorState message={error} onRetry={() => void loadDatasets()} />;

  return (
    <>
      <Panel title="Dataset versions" id="versions-heading">
        <p className="muted">
          A version is a separate record from a published map layer. Adoption adds a derived asset
          to a draft version and grants no permission.
        </p>
        <div className="filters">
          <Field label="Dataset">
            <select value={slug} onChange={(event) => selectDataset(event.target.value)}>
              {datasets.map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.title} ({item.slug})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Version">
            <select value={versionId} onChange={(event) => setVersionId(event.target.value)}>
              {(dataset?.versions ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label} — {item.status}
                </option>
              ))}
            </select>
          </Field>
        </div>
        {dataset?.versions.length === 0 ? (
          <p className="muted">This dataset has no version yet. Create a draft below.</p>
        ) : null}
      </Panel>

      <Panel title="Create a draft version" id="create-version-heading">
        <form
          className="filters"
          onSubmit={(event) => {
            event.preventDefault();
            void createVersion();
          }}
        >
          <Field label="Label">
            <input value={label} onChange={(event) => setLabel(event.target.value)} placeholder="v2" />
          </Field>
          <Field label="CRS" hint="Explicit; nothing is inferred from an artifact.">
            <input value={crs} onChange={(event) => setCrs(event.target.value)} placeholder="EPSG:32646" />
          </Field>
          <Field label="Vertical datum">
            <select value={verticalDatum} onChange={(event) => setVerticalDatum(event.target.value)}>
              {["EGM96", "EGM2008", "MSL", "BTM", "PWD_GAUGE", "ELLIPSOIDAL", "UNKNOWN"].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Access route">
            <select value={accessRoute} onChange={(event) => setAccessRoute(event.target.value)}>
              {["open", "registration", "request", "paid", "view_only"].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Supersedes" hint="Optional label of an earlier version.">
            <input
              value={supersedes}
              onChange={(event) => setSupersedes(event.target.value)}
              placeholder="v1"
            />
          </Field>
          <div className="filters__actions">
            <Button type="submit" disabled={busy !== null || label.trim() === ""}>
              {busy === "create" ? "Creating…" : "Create draft"}
            </Button>
          </div>
        </form>
      </Panel>

      {notice ? <p className="muted" role="status">{notice}</p> : null}
      {error ? <p className="form-error" role="alert">{error}</p> : null}

      {detailState === "loading" ? <Loading label="Loading version" /> : null}
      {detailState === "error" ? (
        <ErrorState message={error || "The version could not be read."} onRetry={() => void loadDetail(versionId)} />
      ) : null}

      {detail && detailState === "ready" ? (
        <>
          <Panel title={`${detail.label} — ${detail.status}`} id="version-overview-heading">
            <p className="muted">
              {detail.dataset_title} · {detail.crs ?? "no CRS recorded"} ·{" "}
              {detail.access_route} · vertical datum {detail.vertical_datum}
            </p>
            <div className="badge-row">
              <Badge tone={statusTone(detail.status)}>{detail.status}</Badge>
              <Badge tone={detail.publish_ready ? "ok" : "warn"}>
                {detail.publish_ready ? "publication checks passing" : "publication not ready"}
              </Badge>
              {detail.validation ? (
                <Badge tone={verdictTone(detail.validation.verdict)}>
                  validation: {detail.validation.verdict}
                </Badge>
              ) : (
                <Badge tone="neutral">not validated</Badge>
              )}
            </div>
            <p className="muted">{detail.note}</p>
            <div className="filters__actions">
              <Button onClick={() => void validate()} disabled={busy !== null}>
                {busy === "validate" ? "Validating…" : "Validate version and artifacts"}
              </Button>
            </div>
          </Panel>

          <Panel title="Publication readiness" id="readiness-heading">
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Check</th>
                    <th scope="col">State</th>
                    <th scope="col">Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.readiness.map((item) => (
                    <tr key={item.check}>
                      <td>{item.check}</td>
                      <td>
                        <Badge tone={item.passed ? "ok" : "warn"}>
                          {item.passed ? "pass" : "attention"}
                        </Badge>
                      </td>
                      <td>{item.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          <Panel title="Adopt a derived product" id="adopt-heading">
            <form
              className="filters"
              onSubmit={(event) => {
                event.preventDefault();
                void adopt();
              }}
            >
              <Field label="Derived product id" hint="Only a succeeded, validated product can be adopted.">
                <input
                  value={productId}
                  onChange={(event) => setProductId(event.target.value)}
                  placeholder="00000000-0000-0000-0000-000000000000"
                />
              </Field>
              <Field label="Note">
                <input
                  value={adoptionNote}
                  onChange={(event) => setAdoptionNote(event.target.value)}
                  placeholder="Why this product is adopted"
                />
              </Field>
              <div className="filters__actions">
                <Button
                  type="submit"
                  disabled={busy !== null || !versionId || productId.trim() === ""}
                >
                  {busy === "adopt" ? "Adopting…" : "Adopt into this version"}
                </Button>
              </div>
            </form>
            <p className="muted">
              Adoption requires a draft destination whose CRS matches the artifact. It never
              overwrites an asset and never copies a permission.
            </p>
          </Panel>

          <Panel title="Completeness and lifecycle" id="completeness-heading">
            <p className="muted">
              Completeness: <strong>{String(detail.completeness?.state ?? "not_defined")}</strong> ·
              Technical qualification:{" "}
              <strong>{String(detail.lifecycle?.technical_qualification ?? "not_defined")}</strong> ·
              Permission approval:{" "}
              <strong>{String(detail.lifecycle?.permission_approval ?? "not_approved")}</strong> ·
              Publication: <strong>{String(detail.lifecycle?.publication ?? detail.status)}</strong>
            </p>
            <p className="muted">
              {detail.completeness?.manifest_defined
                ? `Expected assets: ${String(detail.completeness?.present_required_count ?? 0)} of ${String(detail.completeness?.required_count ?? 0)} required present (${String(detail.completeness?.asset_count ?? 0)} stored).`
                : "No expected asset manifest is defined. Completeness is not evaluated."}
            </p>
          </Panel>

          <Panel title="Assets and provenance" id="assets-heading">
            {detail.assets.length === 0 ? (
              <EmptyState
                title="No asset in this version"
                detail="A derived asset appears here after adoption; validation checks its checksum and pixels."
              />
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Asset</th>
                      <th scope="col">Role</th>
                      <th scope="col">CRS</th>
                      <th scope="col">SHA-256</th>
                      <th scope="col">Provenance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.assets.map((asset) => (
                      <tr key={asset.asset_id}>
                        <td>
                          {asset.filename}
                          <span className="cell-sub">{short(asset.asset_id)}</span>
                        </td>
                        <td>{asset.role}</td>
                        <td>{asset.crs ?? "—"}</td>
                        <td>{short(asset.sha256, 16)}</td>
                        <td>
                          {asset.derived ? (
                            <details>
                              <summary>
                                {asset.derived.operation} v{asset.derived.operation_version} ·{" "}
                                {asset.derived.backend}
                              </summary>
                              <ul className="muted">
                                <li>Product: {asset.derived.product_id}</li>
                                <li>Job: {asset.derived.job_id} ({asset.derived.job_status})</li>
                                <li>Source asset: {asset.derived.source_asset_id}</li>
                                <li>Source checksum: {asset.derived.source_checksum ?? "—"}</li>
                                <li>Output checksum: {asset.derived.output_checksum}</li>
                                <li>Parameters: {JSON.stringify(asset.derived.parameters)}</li>
                                <li>Software: {JSON.stringify(asset.derived.software_versions)}</li>
                                <li>NoData: {asset.derived.nodata ?? "none"}</li>
                                <li>
                                  Adopted:{" "}
                                  {asset.derived.adopted_at
                                    ? new Date(asset.derived.adopted_at).toLocaleString("en-GB")
                                    : "—"}
                                </li>
                                <li>
                                  Source version:{" "}
                                  {String(asset.derived.source.source_version ?? "—")}
                                </li>
                              </ul>
                            </details>
                          ) : (
                            <span className="muted">n/a</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel title="Validation findings" id="findings-heading">
            {!detail.validation ? (
              <EmptyState
                title="No validation run"
                detail="Run validation to record findings with stable rule codes."
              />
            ) : (
              <>
                <p className="muted">
                  Run {short(detail.validation.run_id, 16)} · verdict{" "}
                  {detail.validation.verdict} · {detail.validation.blocking_failures} blocking ·{" "}
                  {detail.validation.warning_failures} warning(s)
                </p>
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">Rule</th>
                        <th scope="col">Severity</th>
                        <th scope="col">State</th>
                        <th scope="col">Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.validation.findings.map((finding, index) => (
                        <tr key={`${finding.rule_code}-${finding.asset_id ?? "version"}-${index}`}>
                          <td>{finding.rule_code}</td>
                          <td>{finding.severity}</td>
                          <td>
                            <Badge tone={finding.passed ? "ok" : finding.severity === "info" ? "neutral" : "danger"}>
                              {finding.passed ? "pass" : "finding"}
                            </Badge>
                          </td>
                          <td>{finding.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </Panel>

          <Panel title="Version history" id="history-heading">
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Label</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col">Supersedes</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.history.map((item) => (
                    <tr key={item.id} className={item.id === detail.id ? "is-selected" : undefined}>
                      <td>
                        <button className="link" onClick={() => setVersionId(item.id)}>
                          {item.label}
                        </button>
                      </td>
                      <td>
                        <Badge tone={statusTone(item.status)}>{item.status}</Badge>
                      </td>
                      <td>{new Date(item.created_at).toLocaleString("en-GB")}</td>
                      <td>{item.supersedes ? short(item.supersedes) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      ) : null}
    </>
  );
}
