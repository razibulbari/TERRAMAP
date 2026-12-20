import { useCallback, useEffect, useState } from "react";

import { Badge, Button, ErrorState, Field, Loading, Panel } from "../../components/ui";
import {
  api,
  ApiError,
  type CuratorDataset,
  type CuratorLicence,
  type LayerCreateResult,
  type PilotCandidate,
  type PilotReadiness,
  type PublishResult,
  type ValidationResult,
} from "../../lib/api";
import { dateWithPrecision, text } from "../../lib/format";

const ACTIONS = [
  { key: "internal_view", label: "Internal view" },
  { key: "internal_analysis", label: "Internal analysis" },
  { key: "public_view", label: "Public view" },
  { key: "public_download", label: "Public download" },
  { key: "redistribution", label: "Redistribution" },
];

const NOTE_MINIMUM = 10;

function reviewTone(status: string): "ok" | "warn" | "danger" | "info" | "neutral" {
  if (status === "approved") return "ok";
  if (status === "rejected") return "danger";
  if (status === "under_review") return "info";
  if (status === "unreviewed") return "warn";
  return "neutral";
}

function versionTone(status: string): "ok" | "warn" | "danger" | "info" | "neutral" {
  if (status === "published") return "ok";
  if (status === "validated") return "info";
  if (status === "rejected") return "danger";
  if (status === "draft" || status === "validating") return "warn";
  return "neutral";
}

function stageTone(status: string): "ok" | "warn" | "danger" | "neutral" {
  if (status === "complete") return "ok";
  if (status === "blocked") return "danger";
  if (status === "pending") return "warn";
  return "neutral";
}

function gateTone(status: string): "ok" | "warn" | "danger" | "info" | "neutral" {
  if (status === "qualified" || status === "approved") return "ok";
  if (status === "failed" || status === "rejected" || status === "revoked") return "danger";
  if (status === "pending") return "warn";
  return "neutral";
}

export function CurationPage() {
  const [licences, setLicences] = useState<CuratorLicence[]>([]);
  const [datasets, setDatasets] = useState<CuratorDataset[]>([]);
  const [candidates, setCandidates] = useState<PilotCandidate[]>([]);
  const [readiness, setReadiness] = useState<Record<string, PilotReadiness>>({});
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<{ tone: "ok" | "danger"; text: string } | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const [licenceRows, datasetRows, candidateRows] = await Promise.all([
        api.curatorLicences(),
        api.curatorDatasets(),
        api.pilotCandidates(),
      ]);
      const readinessPairs = await Promise.all(
        candidateRows.map(async (candidate) => {
          const stages = await api.pilotReadiness(candidate.id);
          return [candidate.id, stages] as const;
        }),
      );
      setLicences(licenceRows);
      setDatasets(datasetRows);
      setCandidates(candidateRows);
      setReadiness(Object.fromEntries(readinessPairs));
      setState("ready");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Unknown error");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const noteReady = note.trim().length >= NOTE_MINIMUM;

  async function run(key: string, work: () => Promise<string>) {
    setBusy(key);
    setOutcome(null);
    try {
      const message = await work();
      setOutcome({ tone: "ok", text: message });
      await load();
    } catch (caught) {
      setOutcome({
        tone: "danger",
        text:
          caught instanceof ApiError
            ? `${caught.code}: ${caught.message}`
            : caught instanceof Error
              ? caught.message
              : "Request failed.",
      });
    } finally {
      setBusy(null);
    }
  }

  function review(code: string, status: "approved" | "rejected") {
    void run(`${code}:${status}`, async () => {
      const licence = await api.reviewLicence(
        code,
        status,
        note.trim(),
        evidenceRef.trim() || null,
      );
      return `${licence.code} is now ${licence.review_status}. The decision is in the audit log.`;
    });
  }

  function decidePermission(code: string, action: string, allowed: boolean) {
    void run(`${code}:${action}`, async () => {
      const licence = await api.decideLicencePermission(
        code,
        action,
        allowed,
        note.trim() || null,
        evidenceRef.trim() || null,
      );
      const row = licence.permissions.find((item) => item.action === action);
      return `${licence.code} ${action} is now ${row?.allowed ? "allowed" : "denied"}.`;
    });
  }

  function validate(dataset: CuratorDataset, label: string) {
    void run(`${dataset.slug}:${label}:validate`, async () => {
      const result: ValidationResult = await api.validateVersion(dataset.slug, label);
      const failed = result.findings.filter((item) => !item.passed);
      return result.passed
        ? `${dataset.slug} ${label} passed validation (${result.findings.length} findings, ${failed.length} failed). Status: ${result.status}.`
        : `${dataset.slug} ${label} failed validation with ${result.blocking_failures} blocking findings: ${failed
            .map((item) => item.rule_code)
            .join(", ")}.`;
    });
  }

  function publish(dataset: CuratorDataset, label: string) {
    void run(`${dataset.slug}:${label}:publish`, async () => {
      const result: PublishResult = await api.publishVersion(dataset.slug, label);
      const visible = Object.entries(result.visible_to)
        .filter(([, allowed]) => allowed)
        .map(([action]) => action);
      return visible.length
        ? `${result.dataset} ${result.version} is published. Visible for: ${visible.join(", ")}.`
        : `${result.dataset} ${result.version} is published, but every action is still denied, so no caller can see it.`;
    });
  }

  function createLayer(dataset: CuratorDataset, label: string) {
    void run(`${dataset.slug}:${label}:layer`, async () => {
      const result: LayerCreateResult = await api.createVersionLayer(dataset.slug, label);
      return `Layer ${result.slug} created (${result.tile_mode} ${result.tile_format}, asset ${result.asset_sha256.slice(0, 12)}…). It is listed in the Map workspace when the caller is allowed to view the version.`;
    });
  }

  function downloadCandidateTemplate() {
    const template = {
      source_id: "replace-with-source-id",
      provider: "replace-with-publisher",
      dataset_slug: "replace-with-dataset-slug",
      version_label: "v1",
      licence_code: "replace-with-licence-code",
      expected_sha256: "0".repeat(64),
      file_size_bytes: 1,
      source_url: "https://example.invalid/source",
      observation_start: null,
      observation_end: null,
      observation_precision: "unknown",
      bbox_west: 0,
      bbox_south: 0,
      bbox_east: 1,
      bbox_north: 1,
      allowed_actions: ["internal_view", "internal_analysis"],
      qualification_evidence: "docs/quality/qualification-evidence.json",
      evidence: {},
    };
    const blob = new Blob([JSON.stringify(template, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "pilot-candidate-template.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  function registerCandidateFile(file: File) {
    void run(`candidate-file:${file.name}`, async () => {
      const raw = await file.text();
      let parsed: unknown;
      try {
        parsed = JSON.parse(raw);
      } catch {
        throw new Error("The candidate file is not valid JSON.");
      }
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("The candidate file must contain one JSON object.");
      }
      const created = await api.registerPilotCandidate(parsed as Record<string, unknown>);
      return `${created.dataset_slug} ${created.version_label} registered. Technical status: ${created.technical_status} (${created.technical_status === "qualified" ? "verified from submitted evidence" : "not qualified; review failed checks"}).`;
    });
  }

  function requestAdmission(candidate: PilotCandidate) {
    void run(`candidate:${candidate.id}:request`, async () => {
      const admission = await api.requestPilotAdmission(candidate.id);
      return `${candidate.dataset_slug} ${candidate.version_label}: admission ${admission.id} requested. A curator must approve it explicitly.`;
    });
  }

  function decideAdmission(
    candidate: PilotCandidate,
    decision: "approved" | "rejected" | "revoked",
  ) {
    if (!candidate.admission_id) return;
    const admissionId = candidate.admission_id;
    void run(`admission:${admissionId}:${decision}`, async () => {
      const result = await api.decidePilotAdmission(admissionId, decision, note.trim());
      return `${result.dataset_slug} ${result.version_label}: admission is now ${result.status}.`;
    });
  }

  if (state === "loading") {
    return (
      <div className="page">
        <header className="page__header">
          <h1>Curation</h1>
        </header>
        <Loading label="Loading curation queue" />
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className="page">
        <header className="page__header">
          <h1>Curation</h1>
        </header>
        <ErrorState message={error} onRetry={() => void load()} />
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page__header">
        <h1>Curation</h1>
        <p className="page__lead">
          Licence review and publication control. Every decision needs a note, is written to the
          append-only audit log, and takes effect one action at a time. Approving a licence grants
          nothing by itself.
        </p>
      </header>

      <Panel title="Review note" id="curation-note-heading">
        <Field
          label="Note"
          hint={`At least ${NOTE_MINIMUM} characters. The API records it with each decision.`}
        >
          <textarea
            rows={3}
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Source licence checked, conditions recorded, reviewer initials…"
          />
        </Field>
        <Field
          label="Evidence reference (optional)"
          hint="Link or document reference for the licence review or permission decision. Do not paste private licence text."
        >
          <input
            value={evidenceRef}
            onChange={(event) => setEvidenceRef(event.target.value)}
            placeholder="e.g. email-2026-12-17 or PUM section 4"
            maxLength={1000}
          />
        </Field>
        {!noteReady ? (
          <p className="muted">A note is required before any decision. The buttons stay disabled.</p>
        ) : null}
      </Panel>

      {outcome ? (
        <p
          className={outcome.tone === "ok" ? "state state--empty" : "state state--error"}
          role="status"
        >
          {outcome.text}
        </p>
      ) : null}

      <Panel title="Licences" id="curation-licences-heading">
        <div className="stack">
          {licences.map((licence) => (
            <section key={licence.code} className="curation-card" aria-label={licence.code}>
              <header className="curation-card__header">
                <div>
                  <p className="curation-card__code">{licence.code}</p>
                  <p className="muted">{licence.name}</p>
                </div>
                <div className="curation-card__meta">
                  <Badge tone={reviewTone(licence.review_status)}>{licence.review_status}</Badge>
                  <span className="muted">
                    {licence.datasets} dataset{licence.datasets === 1 ? "" : "s"}
                  </span>
                </div>
              </header>

              <div className="curation-card__actions">
                <Button
                  onClick={() => review(licence.code, "approved")}
                  disabled={!noteReady || busy !== null}
                >
                  Approve
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => review(licence.code, "rejected")}
                  disabled={!noteReady || busy !== null}
                >
                  Reject
                </Button>
              </div>

              <table className="table table--dense">
                <caption className="visually-hidden">Permissions for {licence.code}</caption>
                <thead>
                  <tr>
                    <th scope="col">Action</th>
                    <th scope="col">Decision</th>
                    <th scope="col">Condition</th>
                  </tr>
                </thead>
                <tbody>
                  {ACTIONS.map((action) => {
                    const row = licence.permissions.find((item) => item.action === action.key);
                    const allowed = row?.allowed ?? false;
                    return (
                      <tr key={action.key}>
                        <td>{action.label}</td>
                        <td>
                          <Badge tone={allowed ? "ok" : "warn"}>{allowed ? "allowed" : "denied"}</Badge>
                          <span className="cell-sub">
                            {row?.decision_state ?? (allowed ? "approved" : "unreviewed")}
                            {row?.evidence_reference ? ` · ${row.evidence_reference}` : ""}
                          </span>
                        </td>
                        <td>
                          <div className="curation-card__toggle">
                            <span className="muted">{text(row?.condition_text)}</span>
                            <Button
                              variant="ghost"
                              onClick={() => decidePermission(licence.code, action.key, !allowed)}
                              disabled={
                                !noteReady ||
                                busy !== null ||
                                licence.review_status !== "approved"
                              }
                            >
                              {allowed ? "Deny" : "Allow"}
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {licence.evidence && licence.evidence.length > 0 ? (
                <div className="stack">
                  <p className="curation-card__code">Recorded evidence ({licence.evidence.length})</p>
                  {licence.evidence.map((item) => (
                    <div key={item.id} className="note">
                      <strong>{item.title}</strong>{" "}
                      <Badge tone="info">{item.topic}</Badge>
                      <span className="cell-sub">
                        {" "}
                        accessed {item.accessed_on}
                        {item.supports.length ? ` · supports ${item.supports.join(", ")}` : ""}
                      </span>
                      <br />
                      <a href={item.source_url} target="_blank" rel="noreferrer noopener">
                        {item.source_url}
                      </a>
                      <br />
                      {item.finding}
                    </div>
                  ))}
                </div>
              ) : (
                <p className="note">No structured evidence is recorded for this licence yet.</p>
              )}
              {licence.review_status !== "approved" ? (
                <p className="note">
                  Permissions stay blocked until this licence is approved. Deny is the default.
                </p>
              ) : null}
            </section>
          ))}
        </div>
      </Panel>

      <Panel title="Pilot candidates" id="curation-pilot-candidates-heading">
        <p className="note">
          Real-data admission is default-deny. Each candidate shows five separate stages:
          technical qualification, licence review, permission selection, curator approval, and
          ingestion or publication readiness. Registering evidence or approving a licence never
          approves an admission.
        </p>
        <div className="curation-card__actions">
          <label className="field">
            <span>Register candidate JSON package</span>
            <input
              type="file"
              accept="application/json,.json"
              disabled={busy !== null}
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) registerCandidateFile(file);
                event.target.value = "";
              }}
            />
          </label>
          <Button variant="ghost" onClick={downloadCandidateTemplate}>
            Download JSON template
          </Button>
        </div>
        {candidates.length === 0 ? (
          <p className="note">No pilot candidates are registered.</p>
        ) : (
          <div className="stack">
            {candidates.map((candidate) => {
              const stages = readiness[candidate.id];
              const admissionStatus = candidate.admission_status;
              const artifact = candidate.evidence.artifact;
              const source = candidate.evidence.source;
              const checks = candidate.evidence.technical_checks ?? [];
              return (
                <section
                  key={candidate.id}
                  className="curation-card"
                  aria-label={`${candidate.dataset_slug} ${candidate.version_label}`}
                >
                  <header className="curation-card__header">
                    <div>
                      <p className="curation-card__code">
                        {candidate.dataset_slug} · {candidate.version_label}
                      </p>
                      <p className="muted">
                        {candidate.provider} · {candidate.licence_code}
                      </p>
                    </div>
                    <div className="curation-card__meta">
                      <Badge tone={gateTone(candidate.technical_status)}>
                        technical: {candidate.technical_status}
                      </Badge>
                      <Badge tone={gateTone(admissionStatus ?? "not_started")}>
                        admission: {admissionStatus ?? "not requested"}
                      </Badge>
                    </div>
                  </header>

                  <table className="table table--dense">
                    <caption className="visually-hidden">
                      Exact package binding for {candidate.dataset_slug}
                    </caption>
                    <tbody>
                      <tr>
                        <th scope="row">Source</th>
                        <td>
                          {candidate.source_id} ·{" "}
                          <a href={candidate.source_url} target="_blank" rel="noreferrer noopener">
                            {candidate.source_url}
                          </a>
                        </td>
                      </tr>
                      <tr>
                        <th scope="row">Exact bytes</th>
                        <td>
                          <code>{candidate.expected_sha256}</code> · {candidate.file_size_bytes} bytes
                        </td>
                      </tr>
                      <tr>
                        <th scope="row">Allowed bbox</th>
                        <td>{candidate.bbox.join(", ")} (west, south, east, north)</td>
                      </tr>
                      <tr>
                        <th scope="row">Admitted actions</th>
                        <td>{candidate.allowed_actions.join(", ") || "none"}</td>
                      </tr>
                      <tr>
                        <th scope="row">Qualification evidence</th>
                        <td>{candidate.qualification_evidence ?? "not recorded"}</td>
                      </tr>
                      {artifact ? (
                        <tr>
                          <th scope="row">Artifact evidence</th>
                          <td>
                            {String(artifact.feature_count ?? "?")} features ·{" "}
                            {String(artifact.crs ?? "CRS not recorded")} · attribution:{" "}
                            {String(artifact.attribution ?? "not recorded")} · bbox{" "}
                            {Array.isArray(artifact.bbox) ? artifact.bbox.join(", ") : "not recorded"}
                          </td>
                        </tr>
                      ) : null}
                      {source ? (
                        <tr>
                          <th scope="row">Source lineage</th>
                          <td>
                            snapshot <code>{String(source.snapshot_sha256 ?? "not recorded")}</code>
                            <br />
                            {String(source.acquisition_method ?? "method not recorded")} · acquired{" "}
                            {source.acquisition_timestamp
                              ? String(source.acquisition_timestamp)
                              : "timestamp not recorded"}
                          </td>
                        </tr>
                      ) : null}
                    </tbody>
                  </table>

                  {checks.length > 0 ? (
                    <details>
                      <summary>
                        Technical checks ({checks.filter((item) => item.passed).length}/
                        {checks.length} passed)
                      </summary>
                      <ul>
                        {checks.map((item) => (
                          <li key={item.name}>
                            <Badge tone={item.passed ? "ok" : "danger"}>
                              {item.passed ? "passed" : "failed"}
                            </Badge>{" "}
                            {item.name}
                          </li>
                        ))}
                      </ul>
                    </details>
                  ) : (
                    <p className="note">
                      No technical evidence has been submitted. The candidate cannot request an
                      admission.
                    </p>
                  )}

                  {stages ? (
                    <div className="stack">
                      <p className="curation-card__code">Readiness stages</p>
                      <ul className="stack">
                        {stages.stages.map((stage) => (
                          <li key={stage.name}>
                            <Badge tone={stageTone(stage.status)}>{stage.status}</Badge>{" "}
                            <strong>{stage.label}</strong>
                            <span className="cell-sub"> {stage.detail}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <div className="curation-card__actions">
                    {!candidate.admission_id && candidate.technical_status === "qualified" ? (
                      <Button
                        onClick={() => requestAdmission(candidate)}
                        disabled={busy !== null}
                      >
                        Request admission
                      </Button>
                    ) : null}
                    {candidate.admission_id && admissionStatus === "pending" ? (
                      <>
                        <Button
                          onClick={() => decideAdmission(candidate, "approved")}
                          disabled={!noteReady || busy !== null || !stages?.ready_for_approval}
                        >
                          Approve admission
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => decideAdmission(candidate, "rejected")}
                          disabled={!noteReady || busy !== null}
                        >
                          Reject admission
                        </Button>
                      </>
                    ) : null}
                    {candidate.admission_id && admissionStatus === "approved" ? (
                      <Button
                        variant="ghost"
                        onClick={() => decideAdmission(candidate, "revoked")}
                        disabled={!noteReady || busy !== null}
                      >
                        Revoke admission
                      </Button>
                    ) : null}
                    {candidate.admission_id ? (
                      <span className="muted">Admission {candidate.admission_id}</span>
                    ) : null}
                  </div>
                  {candidate.technical_status !== "qualified" ? (
                    <p className="note">
                      Fix or resubmit the technical checks before requesting an admission.
                    </p>
                  ) : null}
                  {candidate.admission_id && admissionStatus === "pending" && stages && !stages.ready_for_approval ? (
                    <p className="note">
                      Approval stays disabled until licence review, permissions and technical
                      qualification are complete.
                    </p>
                  ) : null}
                </section>
              );
            })}
          </div>
        )}
      </Panel>

      <Panel title="Datasets and versions" id="curation-datasets-heading">
        <div className="table-wrap">
          <table className="table">
            <caption className="visually-hidden">Datasets, versions and publication controls</caption>
            <thead>
              <tr>
                <th scope="col">Dataset</th>
                <th scope="col">Licence</th>
                <th scope="col">Version</th>
                <th scope="col">Status</th>
                <th scope="col">CRS</th>
                <th scope="col">Observed</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {datasets.flatMap((dataset) =>
                (dataset.versions.length ? dataset.versions : [null]).map((version) => (
                  <tr key={`${dataset.slug}:${version?.label ?? "none"}`}>
                    <td>
                      <span className="cell-title">{dataset.title}</span>
                      <span className="cell-sub">{dataset.slug}</span>
                    </td>
                    <td>
                      {dataset.licence_code ? (
                        <>
                          <span>{dataset.licence_code}</span>
                          <span className="cell-sub">
                            <Badge tone={reviewTone(dataset.licence_review_status ?? "unreviewed")}>
                              {dataset.licence_review_status ?? "unreviewed"}
                            </Badge>
                          </span>
                        </>
                      ) : (
                        "Not recorded"
                      )}
                    </td>
                    <td>{version?.label ?? "No version"}</td>
                    <td>
                      {version ? (
                        <Badge tone={versionTone(version.status)}>{version.status}</Badge>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{version?.crs ?? "Not recorded"}</td>
                    <td>
                      {dateWithPrecision(
                        version?.observation_start ?? null,
                        version ? "day" : "unknown",
                      )}
                    </td>
                    <td>
                      {version ? (
                        <div className="curation-card__actions">
                          <Button
                            variant="ghost"
                            onClick={() => validate(dataset, version.label)}
                            disabled={busy !== null || version.status === "published"}
                          >
                            Validate
                          </Button>
                          <Button
                            variant="ghost"
                            onClick={() => publish(dataset, version.label)}
                            disabled={busy !== null || version.status !== "validated"}
                          >
                            Publish
                          </Button>
                          <Button
                            variant="ghost"
                            onClick={() => createLayer(dataset, version.label)}
                            disabled={busy !== null || version.status !== "published"}
                          >
                            Create map layer
                          </Button>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
        <p className="note">
          Publish is enabled only for a validated version with an approved licence. Draft versions
          are never visible to readers, whichever endpoint is called. Create map layer is available
          only after publication; it stages the raw vector asset if needed and serves on-demand
          MVT without granting any permission.
        </p>
      </Panel>
    </div>
  );
}
