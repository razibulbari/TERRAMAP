import { useCallback, useEffect, useState } from "react";

import { Badge, Button, ErrorState, Field, Loading, Panel } from "../../components/ui";
import {
  api,
  ApiError,
  type CuratorDataset,
  type CuratorLicence,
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

export function CurationPage() {
  const [licences, setLicences] = useState<CuratorLicence[]>([]);
  const [datasets, setDatasets] = useState<CuratorDataset[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<{ tone: "ok" | "danger"; text: string } | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const [licenceRows, datasetRows] = await Promise.all([
        api.curatorLicences(),
        api.curatorDatasets(),
      ]);
      setLicences(licenceRows);
      setDatasets(datasetRows);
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
        text: caught instanceof ApiError ? `${caught.code}: ${caught.message}` : "Request failed.",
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
              {licence.review_status !== "approved" ? (
                <p className="note">
                  Permissions stay blocked until this licence is approved. Deny is the default.
                </p>
              ) : null}
            </section>
          ))}
        </div>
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
          are never visible to readers, whichever endpoint is called.
        </p>
      </Panel>
    </div>
  );
}
