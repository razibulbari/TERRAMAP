import type { ReactNode } from "react";

import { UNAVAILABLE } from "../lib/format";

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "ok" | "warn" | "danger" | "info";
}) {
  return <span className={`badge badge--${tone}`}>{children}</span>;
}

export function Button({
  children,
  onClick,
  type = "button",
  variant = "primary",
  disabled,
  ariaLabel,
}: {
  children: ReactNode;
  onClick?: () => void;
  type?: "button" | "submit";
  variant?: "primary" | "ghost";
  disabled?: boolean;
  ariaLabel?: string;
}) {
  return (
    <button
      className={`button button--${variant}`}
      type={type}
      onClick={onClick}
      disabled={disabled}
      aria-label={ariaLabel}
    >
      {children}
    </button>
  );
}

export function Panel({
  title,
  actions,
  children,
  id,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="panel" aria-labelledby={id ?? undefined}>
      <header className="panel__header">
        <h2 id={id}>{title}</h2>
        {actions ? <div className="panel__actions">{actions}</div> : null}
      </header>
      {children}
    </section>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <p className="state state--loading" role="status" aria-live="polite">
      {label}…
    </p>
  );
}

export function EmptyState({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="state state--empty">
      <p className="state__title">{title}</p>
      <p className="state__detail">{detail}</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state state--error" role="alert">
      <p className="state__title">Request failed</p>
      <p className="state__detail">{message}</p>
      {onRetry ? (
        <Button variant="ghost" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

export function Unavailable({ label }: { label: string }) {
  return (
    <span className="unavailable" title="The API did not return this value">
      {UNAVAILABLE}
      <span className="visually-hidden">: {label}</span>
    </span>
  );
}

export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <label className="field">
      <span className="field__label">{label}</span>
      {children}
      {hint ? <span className="field__hint">{hint}</span> : null}
    </label>
  );
}

export function Pagination({
  page,
  hasNext,
  hasPrevious,
  onNext,
  onPrevious,
  total,
}: {
  page: number;
  hasNext: boolean;
  hasPrevious: boolean;
  onNext: () => void;
  onPrevious: () => void;
  total: number | null;
}) {
  return (
    <nav className="pagination" aria-label="Pagination">
      <Button variant="ghost" onClick={onPrevious} disabled={!hasPrevious}>
        Previous
      </Button>
      <span className="pagination__status">
        Page {page}
        {total === null ? "" : ` · ${total.toLocaleString("en-GB")} records`}
      </span>
      <Button variant="ghost" onClick={onNext} disabled={!hasNext}>
        Next
      </Button>
    </nav>
  );
}
