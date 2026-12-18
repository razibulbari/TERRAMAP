import { useEffect, useState, type FormEvent } from "react";

import { Badge, Button, Field } from "../../components/ui";
import { api, ApiError, type MapLayer, type RasterRenderConfig } from "../../lib/api";

const MODE_LABELS: Record<string, string> = {
  grayscale: "Grayscale",
  ramp: "Continuous color ramp",
  categorical: "Categorical colors",
  rgb: "RGB composite",
};

type CategoryRow = { value: string; label: string; color: string };

type FormState = {
  mode: string;
  band: number;
  bands: [number, number, number];
  ramp: string;
  categories: CategoryRow[];
  displayMin: string;
  displayMax: string;
  resampling: "nearest" | "bilinear";
};

function initialState(layer: MapLayer): FormState {
  const config: RasterRenderConfig = layer.render?.config ?? { mode: "grayscale" };
  const bandCount = layer.raster?.bands ?? 1;
  const defaults: [number, number, number] = [0, 1, 2]
    .map((index) => (index < bandCount ? index : 0)) as [number, number, number];
  const chosenBands = config.bands && config.bands.length === 3 ? config.bands : defaults;
  return {
    mode: config.mode ?? "grayscale",
    band: config.band ?? 0,
    bands: [chosenBands[0] ?? 0, chosenBands[1] ?? 0, chosenBands[2] ?? 0],
    ramp: config.ramp ?? "greys",
    categories: (config.categories ?? []).map((item) => ({
      value: String(item.value),
      label: item.label ?? "",
      color: item.color,
    })),
    displayMin: config.display_min == null ? "" : String(config.display_min),
    displayMax: config.display_max == null ? "" : String(config.display_max),
    resampling: config.resampling === "bilinear" ? "bilinear" : "nearest",
  };
}

export function RasterRenderControls({
  layer,
  canEdit,
  onUpdated,
}: {
  layer: MapLayer;
  canEdit: boolean;
  onUpdated: (updated: MapLayer) => void;
}) {
  const [form, setForm] = useState<FormState>(() => initialState(layer));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const renderKey = layer.render?.key ?? "";
  const configVersion = layer.render?.config_version ?? 1;

  useEffect(() => {
    setForm(initialState(layer));
    setError(null);
    // Reset the editor when the layer or the persisted configuration changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layer.slug, renderKey, configVersion]);

  useEffect(() => {
    // Keep the confirmation after this editor's own update: the new render key
    // and config version arrive as a prop change in the same render cycle.
    setMessage(null);
  }, [layer.slug]);

  const render = layer.render;
  const raster = layer.raster;
  if (!render || !raster) return null;

  const bands = Math.max(1, raster.bands);
  const isCategorical = form.mode === "categorical";
  const availableModes = render.modes.filter((mode) => mode !== "rgb" || bands >= 3);
  const resamplingOptions = isCategorical ? ["nearest"] : render.resampling;

  function buildConfig(): RasterRenderConfig | { error: string } {
    const config: RasterRenderConfig = {
      mode: form.mode as RasterRenderConfig["mode"],
      resampling: isCategorical ? "nearest" : form.resampling,
    };
    if (form.mode === "rgb") {
      config.bands = [...form.bands];
      if (form.displayMin !== "" || form.displayMax !== "") {
        const minimum = Number(form.displayMin);
        const maximum = Number(form.displayMax);
        if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) {
          return { error: "Display minimum and maximum must both be numbers." };
        }
        config.display_min = minimum;
        config.display_max = maximum;
      }
      return config;
    }
    config.band = form.band;
    if (form.mode === "ramp") config.ramp = form.ramp;
    if (isCategorical) {
      const parsed: { value: number; color: string; label?: string }[] = [];
      for (const row of form.categories) {
        const value = Number(row.value);
        if (row.value.trim() === "" || !Number.isFinite(value)) {
          return { error: `Category value "${row.value}" is not a number.` };
        }
        parsed.push({
          value,
          color: row.color,
          ...(row.label.trim() ? { label: row.label.trim() } : {}),
        });
      }
      if (parsed.length === 0) return { error: "Categorical rendering needs at least one category." };
      config.categories = parsed;
      return config;
    }
    if (form.displayMin === "" || form.displayMax === "") {
      return { error: "Enter a display minimum and maximum." };
    }
    const minimum = Number(form.displayMin);
    const maximum = Number(form.displayMax);
    if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) {
      return { error: "Display minimum and maximum must be numbers." };
    }
    config.display_min = minimum;
    config.display_max = maximum;
    return config;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    if (!canEdit) return;
    const built = buildConfig();
    if ("error" in built) {
      setError(built.error);
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateRasterRender(layer.slug, built);
      onUpdated(updated);
      setMessage(
        `Display configuration version ${updated.render?.config_version ?? "?"} applied. The map reloads the raster tiles.`,
      );
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? `The display configuration was refused: ${failure.code} (${failure.status}). ${failure.message}`
          : "The display configuration could not be saved.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="raster-controls" aria-label={`Raster rendering for ${layer.title}`}>
      <div className="raster-controls__head">
        <h3>Raster rendering</h3>
        <Badge tone="info">config v{configVersion}</Badge>
      </div>
      <p className="cell-sub">
        Display settings are stored separately from the raster values. A change creates a new
        style version and a new tile URL, so old cached tiles cannot be shown for the new
        configuration.
      </p>
      <dl className="facts facts--dense">
        <dt>Mode</dt>
        <dd>{MODE_LABELS[render.config.mode] ?? render.config.mode}</dd>
        <dt>Resampling</dt>
        <dd>
          {render.config.mode === "categorical"
            ? "nearest (forced for categorical data)"
            : render.config.resampling ?? "nearest"}
        </dd>
        <dt>Render key</dt>
        <dd>
          <code>{render.key}</code>
        </dd>
      </dl>
      {!canEdit ? (
        <p className="state__detail">
          This account can view the raster. Changing the published display configuration needs a
          curator or admin role.
        </p>
      ) : (
        <form className="raster-controls__form" onSubmit={submit}>
          <Field label="Rendering mode">
            <select
              value={form.mode}
              onChange={(event) => setForm({ ...form, mode: event.target.value })}
              aria-label="Rendering mode"
            >
              {availableModes.map((mode) => (
                <option key={mode} value={mode}>
                  {MODE_LABELS[mode] ?? mode}
                </option>
              ))}
            </select>
          </Field>

          {form.mode === "rgb" ? (
            <div className="raster-controls__bands">
              {(["Red band", "Green band", "Blue band"] as const).map((label, position) => (
                <Field key={label} label={label}>
                  <select
                    value={form.bands[position] ?? 0}
                    aria-label={label}
                    onChange={(event) => {
                      const next = [...form.bands] as [number, number, number];
                      next[position] = Number(event.target.value);
                      setForm({ ...form, bands: next });
                    }}
                  >
                    {Array.from({ length: bands }, (_, index) => (
                      <option key={index} value={index}>
                        Band {index + 1}
                      </option>
                    ))}
                  </select>
                </Field>
              ))}
            </div>
          ) : (
            <Field label="Band" hint={`The raster has ${bands} band${bands === 1 ? "" : "s"}.`}>
              <select
                value={form.band}
                aria-label="Band"
                onChange={(event) => setForm({ ...form, band: Number(event.target.value) })}
              >
                {Array.from({ length: bands }, (_, index) => (
                  <option key={index} value={index}>
                    Band {index + 1}
                  </option>
                ))}
              </select>
            </Field>
          )}

          {form.mode === "ramp" ? (
            <Field label="Color ramp">
              <select
                value={form.ramp}
                aria-label="Color ramp"
                onChange={(event) => setForm({ ...form, ramp: event.target.value })}
              >
                {render.ramps.map((ramp) => (
                  <option key={ramp} value={ramp}>
                    {ramp.replace("_", " ")}
                  </option>
                ))}
              </select>
            </Field>
          ) : null}

          {isCategorical ? (
            <div className="raster-controls__categories">
              <p className="field__label">Category to color mapping</p>
              {form.categories.map((row, index) => (
                <div className="raster-controls__category" key={index}>
                  <input
                    type="number"
                    step="any"
                    value={row.value}
                    aria-label={`Category ${index + 1} value`}
                    onChange={(event) => {
                      const next = [...form.categories];
                      next[index] = { ...row, value: event.target.value };
                      setForm({ ...form, categories: next });
                    }}
                  />
                  <input
                    type="text"
                    value={row.label}
                    placeholder="Label"
                    aria-label={`Category ${index + 1} label`}
                    onChange={(event) => {
                      const next = [...form.categories];
                      next[index] = { ...row, label: event.target.value };
                      setForm({ ...form, categories: next });
                    }}
                  />
                  <input
                    type="color"
                    value={row.color}
                    aria-label={`Category ${index + 1} color`}
                    onChange={(event) => {
                      const next = [...form.categories];
                      next[index] = { ...row, color: event.target.value };
                      setForm({ ...form, categories: next });
                    }}
                  />
                  <Button
                    variant="ghost"
                    ariaLabel={`Remove category ${index + 1}`}
                    onClick={() => {
                      setForm({
                        ...form,
                        categories: form.categories.filter((_, position) => position !== index),
                      });
                    }}
                  >
                    Remove
                  </Button>
                </div>
              ))}
              <Button
                variant="ghost"
                onClick={() => {
                  const nextValue =
                    form.categories.reduce((max, row) => {
                      const parsed = Number(row.value);
                      return Number.isFinite(parsed) && parsed > max ? parsed : max;
                    }, 0) + 1;
                  setForm({
                    ...form,
                    categories: [
                      ...form.categories,
                      { value: String(nextValue), label: "", color: "#4fb3a0" },
                    ],
                  });
                }}
              >
                Add category
              </Button>
              <p className="field__hint">
                A valid pixel whose value is not listed is drawn transparent, never with an invented
                color.
              </p>
            </div>
          ) : (
            <div className="raster-controls__range">
              <Field
                label="Display minimum"
                hint={
                  form.mode === "rgb" && raster.dtype === "uint8"
                    ? "Leave both blank for the full 0..255 type range."
                    : undefined
                }
              >
                <input
                  type="number"
                  step="any"
                  value={form.displayMin}
                  aria-label="Display minimum"
                  onChange={(event) => setForm({ ...form, displayMin: event.target.value })}
                />
              </Field>
              <Field label="Display maximum">
                <input
                  type="number"
                  step="any"
                  value={form.displayMax}
                  aria-label="Display maximum"
                  onChange={(event) => setForm({ ...form, displayMax: event.target.value })}
                />
              </Field>
            </div>
          )}

          <Field
            label="Resampling"
            hint={
              isCategorical
                ? "Categorical data refuses bilinear interpolation and always uses nearest."
                : "Display resampling only; the stored raster values are unchanged."
            }
          >
            <select
              value={isCategorical ? "nearest" : form.resampling}
              disabled={isCategorical}
              aria-label="Resampling"
              onChange={(event) =>
                setForm({
                  ...form,
                  resampling: event.target.value === "bilinear" ? "bilinear" : "nearest",
                })
              }
            >
              {resamplingOptions.map((method) => (
                <option key={method} value={method}>
                  {method}
                </option>
              ))}
            </select>
          </Field>

          <div className="raster-controls__actions">
            <Button type="submit" disabled={saving}>
              {saving ? "Saving…" : "Apply display configuration"}
            </Button>
          </div>
          {error ? (
            <p className="note note--error" role="alert">
              {error}
            </p>
          ) : null}
          {message ? (
            <p className="note" role="status">
              {message}
            </p>
          ) : null}
        </form>
      )}
    </section>
  );
}
