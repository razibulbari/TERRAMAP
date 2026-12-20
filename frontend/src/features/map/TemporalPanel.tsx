import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { Badge, Button, Field } from "../../components/ui";
import {
  api,
  ApiError,
  type MapLayer,
  type RasterRenderConfig,
  type TemporalDatasetDetail,
  type TemporalDatasetSummary,
  type TemporalJob,
  type TemporalJobCreate,
  type TemporalObservation,
} from "../../lib/api";

type Props = {
  layers: MapLayer[];
  canCreateJobs: boolean;
  canEditRender: boolean;
  onActivateObservation: (datasetSlug: string, layerSlugs: string[]) => void;
  onLayerUpdated: (layer: MapLayer) => void;
};

const OPERATION_LABELS: Record<string, string> = {
  continuous_difference: "Continuous raster difference",
  categorical_transition: "Categorical transition analysis",
  land_cover_transition: "Land-cover transition and area balance",
  temporal_statistics: "Temporal statistics and trend",
};

const DIFFERENCE_MODES: Record<string, string> = {
  difference: "Difference (later minus earlier)",
  absolute_difference: "Absolute difference",
  percentage_change: "Percentage change (excludes earlier = 0)",
  threshold_change: "Threshold-based change mask",
};

export function periodLabel(observation: TemporalObservation): string {
  const start = observation.observation_start;
  const end = observation.observation_end;
  if (!start && !end) return "Observation date unknown";
  if (start && end && start !== end) return `${start} to ${end}`;
  return start ?? (end as string);
}

function apiMessage(failure: unknown): string {
  if (failure instanceof ApiError) {
    return `${failure.code} (${failure.status}): ${failure.message}`;
  }
  return "The request failed.";
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asText(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "—" : String(value);
}

function formatNumber(value: unknown, digits = 2): string {
  const number = asNumber(value);
  if (number === null) return "—";
  return number.toLocaleString("en-GB", {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  });
}

function formatArea(value: unknown): string {
  const number = asNumber(value);
  if (number === null) return "—";
  return `${number.toLocaleString("en-GB", { maximumFractionDigits: 2 })} m²`;
}

function renderLabel(layer: MapLayer | undefined): string {
  if (!layer?.render) return "not renderable";
  const config = layer.render.config;
  if (config.mode === "categorical") {
    return `categorical (${config.categories?.length ?? 0} classes), config key ${layer.render.key}`;
  }
  if (config.mode === "ramp") {
    return `range ${config.display_min ?? "default"}..${config.display_max ?? "default"} (${
      config.ramp ?? "grey"
    }), config key ${layer.render.key}`;
  }
  return `${config.mode}, config key ${layer.render.key}`;
}

export function TemporalPanel({
  layers,
  canCreateJobs,
  canEditRender,
  onActivateObservation,
  onLayerUpdated,
}: Props) {
  const [datasets, setDatasets] = useState<TemporalDatasetSummary[]>([]);
  const [datasetsError, setDatasetsError] = useState<string | null>(null);
  const [datasetsLoading, setDatasetsLoading] = useState(true);
  const [slug, setSlug] = useState<string>("");
  const [detail, setDetail] = useState<TemporalDatasetDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [selectedVersion, setSelectedVersion] = useState<string>("");
  const [compareOn, setCompareOn] = useState(false);
  const [compareA, setCompareA] = useState<string>("");
  const [compareB, setCompareB] = useState<string>("");
  const [compareMode, setCompareMode] = useState<"a" | "b" | "both">("a");
  const [renderMessage, setRenderMessage] = useState<string | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);

  const [operation, setOperation] = useState<string>("land_cover_transition");
  const [differenceMode, setDifferenceMode] = useState<string>("difference");
  const [threshold, setThreshold] = useState<string>("0");
  const [classSchemaText, setClassSchemaText] = useState<string>(
    "1:Water\n2:Vegetation\n3:Cropland\n4:Built-up land\n5:Bare ground",
  );
  const [statSelection, setStatSelection] = useState<string[]>([]);
  const [band, setBand] = useState<string>("0");
  const [creating, setCreating] = useState(false);
  const [jobError, setJobError] = useState<string | null>(null);
  const [job, setJob] = useState<TemporalJob | null>(null);
  const detailRequest = useRef(0);

  useEffect(() => {
    let active = true;
    api
      .temporalDatasets()
      .then((items) => {
        if (!active) return;
        setDatasets(items);
        setDatasetsError(null);
        if (items.length > 0) setSlug((current) => current || items[0]!.slug);
      })
      .catch((failure) => {
        if (active) setDatasetsError(apiMessage(failure));
      })
      .finally(() => {
        if (active) setDatasetsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!slug) {
      setDetail(null);
      return;
    }
    const requestId = ++detailRequest.current;
    let active = true;
    setDetailLoading(true);
    setDetailError(null);
    setJob(null);
    setJobError(null);
    api
      .temporalDataset(slug)
      .then((loaded) => {
        if (!active || requestId !== detailRequest.current) return;
        setDetail(loaded);
        const observations = loaded.observations;
        const latest = observations[observations.length - 1];
        setSelectedVersion(latest?.version_id ?? "");
        setCompareA(observations[Math.max(0, observations.length - 2)]?.version_id ?? "");
        setCompareB(latest?.version_id ?? "");
        setCompareOn(false);
        setCompareMode("a");
        setStatSelection(observations.map((item) => item.version_id));
        setRenderMessage(null);
        setRenderError(null);
      })
      .catch((failure) => {
        if (!active || requestId !== detailRequest.current) return;
        setDetail(null);
        setDetailError(apiMessage(failure));
      })
      .finally(() => {
        if (active && requestId === detailRequest.current) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [slug]);

  useEffect(() => {
    if (!job || !["queued", "running", "cancelling"].includes(job.status)) return;
    let active = true;
    const timer = window.setTimeout(() => {
      api
        .temporalJob(job.id)
        .then((next) => {
          if (active) setJob(next);
        })
        .catch((failure) => {
          if (active) setJobError(apiMessage(failure));
        });
    }, 800);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [job]);

  const observations = detail?.observations ?? [];
  const selected = observations.find((item) => item.version_id === selectedVersion) ?? null;
  const observationA = observations.find((item) => item.version_id === compareA) ?? null;
  const observationB = observations.find((item) => item.version_id === compareB) ?? null;

  const layersBySlug = useMemo(() => {
    const result = new Map<string, MapLayer>();
    for (const layer of layers) result.set(layer.slug, layer);
    return result;
  }, [layers]);

  function layersOf(observation: TemporalObservation | null): string[] {
    if (!observation) return [];
    return observation.layers.map((item) => item.slug);
  }

  function renderableLayersOf(observation: TemporalObservation | null): MapLayer[] {
    if (!observation) return [];
    return observation.layers
      .map((item) => layersBySlug.get(item.slug))
      .filter((item): item is MapLayer => Boolean(item?.render));
  }

  function activateObservation(observation: TemporalObservation) {
    if (!detail) return;
    setSelectedVersion(observation.version_id);
    onActivateObservation(detail.slug, layersOf(observation));
  }

  function activateComparison(mode: "a" | "b" | "both") {
    if (!detail || !observationA || !observationB) return;
    setCompareMode(mode);
    const chosen =
      mode === "a"
        ? layersOf(observationA)
        : mode === "b"
          ? layersOf(observationB)
          : [...layersOf(observationA), ...layersOf(observationB)];
    onActivateObservation(detail.slug, Array.from(new Set(chosen)));
  }

  function setClassSchemaFromLegend() {
    const candidates = renderableLayersOf(observationA ?? selected);
    for (const layer of candidates) {
      const categories = layer.render?.config.categories ?? [];
      if (categories.length > 0) {
        setClassSchemaText(
          categories
            .map((item) => `${item.value}:${item.label ?? `Class ${item.value}`}`)
            .join("\n"),
        );
        return;
      }
    }
  }

  const layersAForRender = renderableLayersOf(observationA);
  const layersBForRender = renderableLayersOf(observationB);
  const sharedRenderConfig =
    layersAForRender.length > 0 &&
    layersBForRender.length > 0 &&
    layersAForRender.every((layer) =>
      layersBForRender.some(
        (other) =>
          Boolean(layer.render?.config) &&
          JSON.stringify(other.render?.config) === JSON.stringify(layer.render?.config),
      ),
    );

  async function applySharedRendering() {
    if (!canEditRender || layersAForRender.length === 0 || layersBForRender.length === 0) return;
    setRenderError(null);
    setRenderMessage(null);
    const reference = layersAForRender[0]!;
    const config = reference.render?.config;
    if (!config) return;
    const updated: MapLayer[] = [];
    try {
      for (const target of layersBForRender) {
        const result = await api.updateRasterRender(
          target.slug,
          JSON.parse(JSON.stringify(config)) as RasterRenderConfig,
        );
        updated.push(result);
        onLayerUpdated(result);
      }
      setRenderMessage(
        `Applied the earlier observation's display configuration to ${updated.length} later layer${
          updated.length === 1 ? "" : "s"
        }. Both observations now use shared ranges and class colors.`,
      );
    } catch (failure) {
      setRenderError(apiMessage(failure));
    }
  }

  function parseClassSchema(): { code: number; label: string }[] | { error: string } {
    const parsed: { code: number; label: string }[] = [];
    const seen = new Set<number>();
    for (const rawLine of classSchemaText.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line) continue;
      const separator = line.indexOf(":");
      if (separator < 1) {
        return { error: `Class schema line "${line}" must be written as code:label.` };
      }
      const codeText = line.slice(0, separator).trim();
      const label = line.slice(separator + 1).trim();
      const code = Number(codeText);
      if (!Number.isInteger(code)) {
        return { error: `Class code "${codeText}" is not an integer.` };
      }
      if (!label) return { error: `Class code ${code} has an empty label.` };
      if (seen.has(code)) return { error: `Class code ${code} appears more than once.` };
      seen.add(code);
      parsed.push({ code, label });
    }
    if (parsed.length < 2) return { error: "A categorical analysis needs at least two classes." };
    return parsed;
  }

  function inputFor(observation: TemporalObservation): {
    version_id: string;
    asset_id?: string | null;
    band: number;
  } {
    const raster = observation.assets.find((item) => item.dtype !== null) ?? observation.assets[0];
    return {
      version_id: observation.version_id,
      asset_id: raster?.asset_id,
      band: Number(band) || 0,
    };
  }

  async function createJob(event: FormEvent) {
    event.preventDefault();
    setJobError(null);
    if (!detail || !canCreateJobs) return;
    let inputs: TemporalJobCreate["inputs"] = [];
    const parameters: Record<string, unknown> = {};
    if (operation === "temporal_statistics") {
      const chosen = observations.filter((item) => statSelection.includes(item.version_id));
      if (chosen.length === 0) {
        setJobError("Select at least one observation for temporal statistics.");
        return;
      }
      inputs = chosen.map(inputFor);
    } else {
      if (!observationA || !observationB) {
        setJobError("Select both an earlier observation (A) and a later observation (B).");
        return;
      }
      if (observationA.version_id === observationB.version_id) {
        setJobError("Choose two different observation versions for comparison.");
        return;
      }
      if (
        (observationA.observation_start ?? "") >= (observationB.observation_start ?? "") ||
        (observationA.observation_end ?? observationA.observation_start ?? "") >=
          (observationB.observation_end ?? observationB.observation_start ?? "")
      ) {
        setJobError(
          "Comparison inputs must be ordered earlier then later. Exchange A and B or choose different periods.",
        );
        return;
      }
      inputs = [inputFor(observationA), inputFor(observationB)];
      if (operation === "continuous_difference") {
        parameters.mode = differenceMode;
        if (differenceMode === "threshold_change") {
          const value = Number(threshold);
          if (!Number.isFinite(value) || value < 0) {
            setJobError("The change threshold must be a non-negative number.");
            return;
          }
          parameters.threshold = value;
        }
      } else {
        const schema = parseClassSchema();
        if ("error" in schema) {
          setJobError(schema.error);
          return;
        }
        parameters.class_schema = schema;
        parameters.resampling = "nearest";
      }
    }
    setCreating(true);
    try {
      const payload: TemporalJobCreate = {
        operation: operation as TemporalJobCreate["operation"],
        inputs,
        parameters,
        idempotency_key: `ui-${detail.slug}-${crypto.randomUUID?.() ?? Date.now()}`,
      };
      const created = await api.createTemporalJob(payload);
      setJob(created);
    } catch (failure) {
      setJobError(apiMessage(failure));
    } finally {
      setCreating(false);
    }
  }

  async function cancelJob() {
    if (!job) return;
    try {
      setJob(await api.cancelTemporalJob(job.id));
    } catch (failure) {
      setJobError(apiMessage(failure));
    }
  }

  async function downloadResult() {
    if (!job) return;
    try {
      const payload = await api.temporalResult(job.id);
      const blob = new Blob([JSON.stringify(payload.result, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `temporal-result-${job.id}.json`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (failure) {
      setJobError(apiMessage(failure));
    }
  }

  return (
    <section className="panel temporal-panel" aria-label="Temporal observations and change analysis">
      <header className="panel__header">
        <h2 id="temporal-panel-title">Temporal observations</h2>
        <div className="panel__actions">
          <Badge tone="info">Mission 024</Badge>
        </div>
      </header>
      <p className="cell-sub">
        Observation dates, publication dates and dataset versions are shown separately. Missing
        periods are never interpolated.
      </p>
      {datasetsLoading ? <p role="status">Loading temporal datasets…</p> : null}
      {datasetsError ? (
        <p className="note note--error" role="alert">
          Temporal datasets could not be loaded: {datasetsError}
        </p>
      ) : null}
      {!datasetsLoading && !datasetsError && datasets.length === 0 ? (
        <p className="cell-sub">No published temporal dataset is visible for this account.</p>
      ) : null}
      {datasets.length > 0 ? (
        <Field label="Temporal dataset" hint="Only published versions allowed for this account appear here.">
          <select
            aria-label="Temporal dataset"
            value={slug}
            onChange={(event) => setSlug(event.target.value)}
          >
            {datasets.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.synthetic ? "SYNTHETIC — " : "REAL — "}
                {item.title}
              </option>
            ))}
          </select>
        </Field>
      ) : null}

      {detailLoading ? <p role="status">Loading observation periods…</p> : null}
      {detailError ? (
        <p className="note note--error" role="alert">
          Observation periods could not be loaded: {detailError}
        </p>
      ) : null}

      {detail ? (
        <>
          <div className="temporal-identity">
            <Badge tone={detail.synthetic ? "warn" : "ok"}>
              {detail.synthetic ? "Synthetic fixture — not real Khulna observations" : "Real-world dataset"}
            </Badge>
            <p className="cell-sub">
              {detail.synthetic
                ? "This dataset is explicitly synthetic and does not represent actual places or historical observations."
                : "This dataset is a qualified real-world source. Check its licence and coverage below."}
            </p>
            <dl className="facts facts--dense">
              <dt>Dataset</dt>
              <dd>{detail.title}</dd>
              <dt>Observations</dt>
              <dd>{detail.observations.length} published version(s)</dd>
              <dt>Licence</dt>
              <dd>{detail.licence ? `${detail.licence.name} (${detail.licence.code})` : "Not declared"}</dd>
              <dt>Attribution</dt>
              <dd>{detail.attribution ?? detail.publisher ?? "None recorded"}</dd>
            </dl>
            {detail.gaps.length > 0 ? (
              <div className="note temporal-gaps" role="note" aria-label="Missing observations">
                <strong>Missing observations</strong>
                <ul>
                  {detail.gaps.map((gap) => (
                    <li key={`${gap.after}-${gap.before}`}>
                      {gap.missing_years.length > 0
                        ? `No observation for ${gap.missing_years.join(", ")}`
                        : gap.missing_months.length > 0
                          ? `No observation for ${gap.missing_months.join(", ")}`
                          : `No observation between ${gap.after} and ${gap.before} (${gap.days} days)`}
                      . {gap.note}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>

          <section aria-label="Observation timeline">
            <h3>Timeline</h3>
            <div className="temporal-timeline" role="group" aria-label="Available observation periods">
              {observations.map((observation) => {
                const active = observation.version_id === selectedVersion;
                return (
                  <button
                    key={observation.version_id}
                    type="button"
                    className={`temporal-timeline__item${active ? " is-active" : ""}`}
                    aria-pressed={active}
                    aria-label={`Show observation ${periodLabel(observation)} version ${observation.version_label}`}
                    onClick={() => activateObservation(observation)}
                  >
                    <span className="temporal-timeline__period">{periodLabel(observation)}</span>{" "}
                    <span className="temporal-timeline__version">version {observation.version_label}</span>
                  </button>
                );
              })}
            </div>
            {selected ? (
              <dl className="facts facts--dense">
                <dt>Selected observation date</dt>
                <dd>{periodLabel(selected)}</dd>
                <dt>Selected version</dt>
                <dd>{selected.version_label}</dd>
                <dt>Publication date</dt>
                <dd>{selected.publication_date ?? "Not recorded"}</dd>
                <dt>Precision</dt>
                <dd>{selected.observation_precision}</dd>
                <dt>Layers</dt>
                <dd>
                  {selected.layers.length > 0
                    ? selected.layers
                        .map((layer) =>
                          layer.renderable ? layer.title : `${layer.title} (not renderable)`,
                        )
                        .join(", ")
                    : "No published layer for this version"}
                </dd>
              </dl>
            ) : (
              <p className="cell-sub">No observation version matches the explicit selection.</p>
            )}
            {selected && selected.layers.length === 0 ? (
              <p className="note">
                This version has no published map layer, so it can be inspected and analysed but
                not drawn in the workspace.
              </p>
            ) : null}
          </section>

          <section aria-label="Compare two observations">
            <h3>Observation comparison</h3>
            <label className="temporal-check">
              <input
                type="checkbox"
                checked={compareOn}
                onChange={(event) => setCompareOn(event.target.checked)}
              />
              Compare two observation versions
            </label>
            {compareOn ? (
              <>
                <Field label="Earlier observation (A)">
                  <select
                    aria-label="Earlier observation (A)"
                    value={compareA}
                    onChange={(event) => setCompareA(event.target.value)}
                  >
                    {observations.map((observation) => (
                      <option key={observation.version_id} value={observation.version_id}>
                        {periodLabel(observation)} — {observation.version_label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Later observation (B)">
                  <select
                    aria-label="Later observation (B)"
                    value={compareB}
                    onChange={(event) => setCompareB(event.target.value)}
                  >
                    {observations.map((observation) => (
                      <option key={observation.version_id} value={observation.version_id}>
                        {periodLabel(observation)} — {observation.version_label}
                      </option>
                    ))}
                  </select>
                </Field>
                {observationA && observationB ? (
                  <div className="note" role="status">
                    <p>
                      <strong>Comparing A:</strong> {observationA.version_label} (
                      {periodLabel(observationA)}) with <strong>B:</strong>{" "}
                      {observationB.version_label} ({periodLabel(observationB)}).
                    </p>
                    <p>
                      One synchronized MapLibre workspace is used; panning, zooming, bearing and
                      extent are shared between before and after views.
                    </p>
                    <p>
                      Shared rendering:{" "}
                      {sharedRenderConfig
                        ? `yes — ${renderLabel(layersAForRender[0])}`
                        : "no — the two observations currently use different display configurations."}
                    </p>
                    <div className="temporal-actions">
                      <Button
                        variant={compareMode === "a" ? "primary" : "ghost"}
                        onClick={() => activateComparison("a")}
                      >
                        Show earlier (A)
                      </Button>
                      <Button
                        variant={compareMode === "b" ? "primary" : "ghost"}
                        onClick={() => activateComparison("b")}
                      >
                        Show later (B)
                      </Button>
                      <Button
                        variant={compareMode === "both" ? "primary" : "ghost"}
                        onClick={() => activateComparison("both")}
                      >
                        Show both
                      </Button>
                    </div>
                    {!sharedRenderConfig && layersAForRender.length > 0 && layersBForRender.length > 0 ? (
                      <div>
                        <p className="note note--error">
                          The display ranges or colour mappings differ. A visual difference may be
                          caused by styling, not by geography.
                        </p>
                        {canEditRender ? (
                          <Button variant="ghost" onClick={applySharedRendering}>
                            Apply A display configuration to B
                          </Button>
                        ) : (
                          <p className="cell-sub">
                            A curator can apply matching display settings before comparing.
                          </p>
                        )}
                      </div>
                    ) : null}
                    {renderMessage ? (
                      <p className="note" role="status">
                        {renderMessage}
                      </p>
                    ) : null}
                    {renderError ? (
                      <p className="note note--error" role="alert">
                        {renderError}
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </>
            ) : (
              <p className="cell-sub">
                Comparison mode switches between two explicit versions in the same map viewport.
                Select two observations to show their dates and versions side by side.
              </p>
            )}
          </section>

          <section aria-label="Temporal analysis job">
            <h3>Change analysis</h3>
            <p className="cell-sub">
              Jobs are reproducible, use immutable input assets, and store outputs as unpublished
              draft derived products. They never publish automatically.
            </p>
            {!canCreateJobs ? (
              <p className="cell-sub">Creating temporal jobs needs a curator or admin role.</p>
            ) : (
              <form className="temporal-job-form" onSubmit={createJob}>
                <Field label="Temporal operation">
                  <select
                    aria-label="Temporal operation"
                    value={operation}
                    onChange={(event) => setOperation(event.target.value)}
                  >
                    {Object.entries(OPERATION_LABELS).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </Field>
                {operation === "temporal_statistics" ? (
                  <fieldset className="temporal-fieldset">
                    <legend>Observations included in the statistics</legend>
                    {observations.map((observation) => (
                      <label className="temporal-check" key={observation.version_id}>
                        <input
                          type="checkbox"
                          checked={statSelection.includes(observation.version_id)}
                          onChange={(event) => {
                            setStatSelection((current) =>
                              event.target.checked
                                ? [...current, observation.version_id]
                                : current.filter((item) => item !== observation.version_id),
                            );
                          }}
                        />
                        {periodLabel(observation)} — {observation.version_label}
                      </label>
                    ))}
                    <Field label="Band index" hint="0-based band index, the same in every observation.">
                      <input
                        type="number"
                        min={0}
                        aria-label="Band index"
                        value={band}
                        onChange={(event) => setBand(event.target.value)}
                      />
                    </Field>
                  </fieldset>
                ) : (
                  <>
                    <Field label="Earlier observation (A)">
                      <select
                        aria-label="Job earlier observation (A)"
                        value={compareA}
                        onChange={(event) => setCompareA(event.target.value)}
                      >
                        {observations.map((observation) => (
                          <option key={observation.version_id} value={observation.version_id}>
                            {periodLabel(observation)} — {observation.version_label}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Later observation (B)">
                      <select
                        aria-label="Job later observation (B)"
                        value={compareB}
                        onChange={(event) => setCompareB(event.target.value)}
                      >
                        {observations.map((observation) => (
                          <option key={observation.version_id} value={observation.version_id}>
                            {periodLabel(observation)} — {observation.version_label}
                          </option>
                        ))}
                      </select>
                    </Field>
                    {operation === "continuous_difference" ? (
                      <>
                        <Field label="Difference mode">
                          <select
                            aria-label="Difference mode"
                            value={differenceMode}
                            onChange={(event) => setDifferenceMode(event.target.value)}
                          >
                            {Object.entries(DIFFERENCE_MODES).map(([value, label]) => (
                              <option key={value} value={value}>
                                {label}
                              </option>
                            ))}
                          </select>
                        </Field>
                        {differenceMode === "threshold_change" ? (
                          <Field label="Change threshold (source units)">
                            <input
                              type="number"
                              step="any"
                              min={0}
                              aria-label="Change threshold"
                              value={threshold}
                              onChange={(event) => setThreshold(event.target.value)}
                            />
                          </Field>
                        ) : null}
                      </>
                    ) : (
                      <>
                        <Field
                          label="Class schema (one code:label per line)"
                          hint="Class codes are explicit labels. They are never subtracted as numbers, and NoData must not be a class code."
                        >
                          <textarea
                            aria-label="Class schema"
                            rows={5}
                            value={classSchemaText}
                            onChange={(event) => setClassSchemaText(event.target.value)}
                          />
                        </Field>
                        <Button variant="ghost" onClick={setClassSchemaFromLegend}>
                          Use class labels from the earlier layer legend
                        </Button>
                      </>
                    )}
                  </>
                )}
                <div className="temporal-actions">
                  <Button type="submit" disabled={creating}>
                    {creating ? "Creating job…" : "Run temporal analysis"}
                  </Button>
                </div>
                {jobError ? (
                  <p className="note note--error" role="alert">
                    {jobError}
                  </p>
                ) : null}
              </form>
            )}
          </section>

          {job ? (
            <section className="temporal-job" aria-label="Temporal job result">
              <h3>Temporal job</h3>
              <dl className="facts facts--dense">
                <dt>Job</dt>
                <dd>
                  <code>{job.id}</code>
                </dd>
                <dt>Operation</dt>
                <dd>{job.operation ? OPERATION_LABELS[job.operation] ?? job.operation : "—"}</dd>
                <dt>Status</dt>
                <dd>
                  <Badge
                    tone={
                      job.status === "succeeded"
                        ? "ok"
                        : job.status === "failed"
                          ? "danger"
                          : job.status === "cancelled"
                            ? "warn"
                            : "info"
                    }
                  >
                    {job.status}
                  </Badge>
                </dd>
                <dt>Progress</dt>
                <dd>{job.progress}%</dd>
                <dt>Backend</dt>
                <dd>{job.backend}</dd>
                {job.derived ? (
                  <>
                    <dt>Derived product</dt>
                    <dd>
                      {job.derived.kind} · {job.derived.format} · unpublished draft
                    </dd>
                    <dt>Output SHA-256</dt>
                    <dd>
                      <code>{job.derived.sha256}</code>
                    </dd>
                  </>
                ) : null}
              </dl>
              {job.error ? (
                <p className="note note--error" role="alert">
                  {job.error.code ?? "JOB_ERROR"}: {job.error.detail ?? "The job failed."}
                </p>
              ) : null}
              {job.can_cancel ? (
                <div className="temporal-actions">
                  <Button variant="ghost" onClick={cancelJob}>
                    Cancel temporal job
                  </Button>
                </div>
              ) : null}
              {job.result ? <TemporalResultView result={job.result} /> : null}
              {job.status === "succeeded" ? (
                <div className="temporal-actions">
                  <Button variant="ghost" onClick={downloadResult}>
                    Download result JSON
                  </Button>
                </div>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

export function TemporalResultView({ result }: { result: Record<string, unknown> }) {
  const operation = asText(result.operation);
  const inputs = asArray(result.inputs).map(asRecord);
  const summary = asRecord(result.summary);
  const alignment = asRecord(result.alignment);
  const matrix = asRecord(result.matrix);

  return (
    <div className="temporal-result" aria-label="Structured temporal result">
      <h4>Result: {OPERATION_LABELS[operation] ?? operation}</h4>
      <p className="cell-sub">
        Algorithm {asText(result.operation_version ?? result.algorithm_version)} · CRS{" "}
        {asText(result.crs)} · resampling {asText(alignment.resampling)} · NoData policy:{" "}
        {asText(result.nodata_policy)}
      </p>
      {inputs.length > 0 ? (
        <table className="temporal-table">
          <caption>Inputs and observation dates</caption>
          <thead>
            <tr>
              <th scope="col">Position</th>
              <th scope="col">Version</th>
              <th scope="col">Observation date</th>
              <th scope="col">Asset SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {inputs.map((item, index) => (
              <tr key={index}>
                <td>{index === 0 ? "Earlier / first" : index === 1 ? "Later / second" : index + 1}</td>
                <td>{asText(item.version_label)}</td>
                <td>
                  {asText(item.observation_start)}
                  {item.observation_end && item.observation_end !== item.observation_start
                    ? ` to ${asText(item.observation_end)}`
                    : ""}
                </td>
                <td>
                  <code>{asText(item.sha256)}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}

      {operation === "continuous_difference" ? (
        <div>
          <h5>Calculated difference summary</h5>
          <dl className="facts facts--dense">
            <dt>Mode</dt>
            <dd>{DIFFERENCE_MODES[asText(summary.mode)] ?? asText(summary.mode)}</dd>
            <dt>Valid pixels</dt>
            <dd>{formatNumber(summary.valid_pixels, 0)}</dd>
            <dt>Excluded NoData pixels</dt>
            <dd>{formatNumber(summary.excluded_pixels, 0)}</dd>
            <dt>Minimum</dt>
            <dd>{formatNumber(summary.minimum, 4)}</dd>
            <dt>Maximum</dt>
            <dd>{formatNumber(summary.maximum, 4)}</dd>
            <dt>Mean</dt>
            <dd>{formatNumber(summary.mean, 4)}</dd>
            <dt>Population standard deviation</dt>
            <dd>{formatNumber(summary.stddev_population, 4)}</dd>
            {summary.mode === "threshold_change" ? (
              <>
                <dt>Changed pixels</dt>
                <dd>{formatNumber(summary.changed_pixels, 0)}</dd>
                <dt>Unchanged pixels</dt>
                <dd>{formatNumber(summary.unchanged_pixels, 0)}</dd>
              </>
            ) : null}
          </dl>
        </div>
      ) : null}

      {operation === "categorical_transition" || operation === "land_cover_transition" ? (
        <div>
          <h5>Calculated transition summary</h5>
          <dl className="facts facts--dense">
            <dt>Valid pixels</dt>
            <dd>{formatNumber(result.valid_pixels ?? summary.valid_pixels, 0)}</dd>
            <dt>Changed pixels</dt>
            <dd>{formatNumber(result.changed_pixels ?? summary.changed_pixels, 0)}</dd>
            <dt>Unchanged pixels</dt>
            <dd>{formatNumber(result.unchanged_pixels ?? summary.unchanged_pixels, 0)}</dd>
            <dt>Excluded NoData pixels</dt>
            <dd>{formatNumber(result.excluded_pixels ?? summary.excluded_pixels, 0)}</dd>
          </dl>
          {operation === "land_cover_transition" ? (
            <>
              <p className="cell-sub">
                Area method: {asText(result.area_method)}; valid area{" "}
                {formatArea(summary.valid_area_m2)}; changed area {formatArea(summary.changed_area_m2)}.
              </p>
              <table className="temporal-table">
                <caption>Class areas, persistence and net change (m²)</caption>
                <thead>
                  <tr>
                    <th scope="col">Class</th>
                    <th scope="col">Area at A</th>
                    <th scope="col">Area at B</th>
                    <th scope="col">Persistent</th>
                    <th scope="col">Gross gain</th>
                    <th scope="col">Gross loss</th>
                    <th scope="col">Net change</th>
                  </tr>
                </thead>
                <tbody>
                  {asArray(summary.classes).map((item) => {
                    const row = asRecord(item);
                    return (
                      <tr key={`${asText(row.code)}`}>
                        <th scope="row">
                          {asText(row.label)} ({asText(row.code)})
                        </th>
                        <td>{formatArea(row.area_a_m2)}</td>
                        <td>{formatArea(row.area_b_m2)}</td>
                        <td>{formatArea(row.persistence_m2)}</td>
                        <td>{formatArea(row.gross_gain_m2)}</td>
                        <td>{formatArea(row.gross_loss_m2)}</td>
                        <td>{formatArea(row.net_change_m2)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </>
          ) : null}
          <TransitionMatrixTable matrix={matrix} />
        </div>
      ) : null}

      {operation === "temporal_statistics" ? (
        <div>
          <h5>Observed values and calculated statistics</h5>
          <table className="temporal-table">
            <caption>Per-observation statistics (observed inputs, calculated statistics)</caption>
            <thead>
              <tr>
                <th scope="col">Observation</th>
                <th scope="col">Valid pixels</th>
                <th scope="col">Min</th>
                <th scope="col">Max</th>
                <th scope="col">Mean</th>
                <th scope="col">Median</th>
                <th scope="col">Population stddev</th>
              </tr>
            </thead>
            <tbody>
              {asArray(result.observations).map((item, index) => {
                const row = asRecord(item);
                const stats = asRecord(row.statistics);
                return (
                  <tr key={`${asText(row.version_id)}-${index}`}>
                    <th scope="row">
                      {asText(row.observation_start)} — {asText(row.version_label)}
                    </th>
                    <td>{formatNumber(stats.count, 0)}</td>
                    <td>{formatNumber(stats.minimum, 4)}</td>
                    <td>{formatNumber(stats.maximum, 4)}</td>
                    <td>{formatNumber(stats.mean, 4)}</td>
                    <td>{stats.median_available ? formatNumber(stats.median, 4) : "omitted (budget)"}</td>
                    <td>{formatNumber(stats.population_stddev, 4)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <TrendView trend={asRecord(result.trend)} />
        </div>
      ) : null}

      {Object.values(asRecord(result.reconciliation)).some((value) => typeof value === "boolean") ? (
        <p className="cell-sub">
          Reconciliation:{" "}
          {Object.entries(asRecord(result.reconciliation))
            .filter(([, value]) => typeof value === "boolean")
            .map(([key, value]) => `${key} ${value ? "passed" : "failed"}`)
            .join(", ")}
        </p>
      ) : null}
    </div>
  );
}

function TransitionMatrixTable({ matrix }: { matrix: Record<string, unknown> }) {
  const counts = asArray(matrix.counts);
  const labels = asArray(matrix.column_labels).map(asText);
  const rowLabels = asArray(matrix.row_labels).map(asText);
  if (counts.length === 0) return null;
  return (
    <div className="temporal-matrix">
      <table className="temporal-table">
        <caption>
          Class-to-class transition matrix (pixels; rows = earlier, columns = later)
        </caption>
        <thead>
          <tr>
            <th scope="col">From \ To</th>
            {labels.map((label) => (
              <th scope="col" key={label}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {counts.map((row, rowIndex) => (
            <tr key={rowLabels[rowIndex] ?? rowIndex}>
              <th scope="row">{rowLabels[rowIndex] ?? `Class ${rowIndex + 1}`}</th>
              {asArray(row).map((value, columnIndex) => (
                <td key={columnIndex}>{formatNumber(value, 0)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TrendView({ trend }: { trend: Record<string, unknown> }) {
  if (trend.available === false) {
    return (
      <p className="note">
        Estimated trend not available: {asText(trend.reason)} (minimum observations{" "}
        {asText(trend.minimum_observations)}).
      </p>
    );
  }
  return (
    <div>
      <h5>Estimated trend (ordinary least squares on actual observation dates)</h5>
      <dl className="facts facts--dense">
        <dt>Slope</dt>
        <dd>{formatNumber(trend.slope_per_year, 6)} per year</dd>
        <dt>R²</dt>
        <dd>{formatNumber(trend.r_squared, 4)}</dd>
        <dt>Two-sided p-value</dt>
        <dd>{formatNumber(trend.p_value, 6)}</dd>
        <dt>Statistically significant (α = 0.05)</dt>
        <dd>{trend.statistically_significant === true ? "yes" : trend.statistically_significant === false ? "no" : "not tested"}</dd>
        <dt>Observations</dt>
        <dd>{formatNumber(trend.observation_count, 0)}</dd>
      </dl>
    </div>
  );
}
