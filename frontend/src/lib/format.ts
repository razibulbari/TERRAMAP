/** Formatting helpers. Missing data is shown as "Not recorded", never as zero. */

export const NOT_RECORDED = "Not recorded";
export const UNAVAILABLE = "Unavailable";

export function text(value: string | null | undefined): string {
  return value && value.trim() !== "" ? value : NOT_RECORDED;
}

export function dateWithPrecision(
  value: string | null,
  precision: string | undefined,
): string {
  if (!value) return NOT_RECORDED;
  if (precision === "year") return value.slice(0, 4);
  if (precision === "month") return value.slice(0, 7);
  return value;
}

export function count(value: number | null | undefined): string {
  return typeof value === "number" ? value.toLocaleString("en-GB") : UNAVAILABLE;
}

export function titleCase(value: string): string {
  return value.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function domainLabel(domain: string): string {
  const labels: Record<string, string> = {
    admin: "Administrative",
    physical: "Physical",
    hydrology: "Hydrology",
    environmental: "Environmental",
    human: "Human",
  };
  return labels[domain] ?? titleCase(domain);
}

export function accessLabel(route: string | null): string {
  if (!route) return NOT_RECORDED;
  const labels: Record<string, string> = {
    open: "Open access",
    registration: "Registration",
    request: "On request",
    paid: "Paid",
    view_only: "View only",
  };
  return labels[route] ?? titleCase(route);
}

export function availabilityLabel(downloadable: boolean | undefined): string {
  if (downloadable === undefined) return NOT_RECORDED;
  return downloadable ? "Download available" : "Download not permitted";
}
