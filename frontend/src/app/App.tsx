import { useEffect, useState } from "react";

import { api, type ReadinessResponse, type VersionResponse } from "../lib/api";

type LoadState =
  | { kind: "loading" }
  | { kind: "ready"; version: VersionResponse; readiness: ReadinessResponse }
  | { kind: "offline"; message: string };

const NOT_BUILT = [
  "Datasets and versions — Phase 2",
  "Ingestion and validation — Phase 2",
  "Map layers and tiles — Phase 3",
  "Analysis tools — Phase 4",
];

export function App() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([api.version(controller.signal), api.ready(controller.signal)])
      .then(([version, readiness]) => setState({ kind: "ready", version, readiness }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "unknown error";
        setState({ kind: "offline", message });
      });
    return () => controller.abort();
  }, []);

  return (
    <main className="shell">
      <header>
        <h1>TERRAMAP</h1>
        <p className="subtitle">Scientific GIS for Khulna District, Bangladesh</p>
      </header>

      <section className="panel" aria-labelledby="status-heading">
        <h2 id="status-heading">System status</h2>
        {state.kind === "loading" && <p className="muted">Checking the API…</p>}
        {state.kind === "offline" && (
          <p className="warn">
            API not reachable. Start the backend on 127.0.0.1:8000. ({state.message})
          </p>
        )}
        {state.kind === "ready" && (
          <dl className="facts">
            <dt>API version</dt>
            <dd>{state.version.app}</dd>
            <dt>Environment</dt>
            <dd>{state.version.environment}</dd>
            <dt>Database</dt>
            <dd>{state.readiness.db ? "reachable" : "unreachable"}</dd>
            <dt>Storage</dt>
            <dd>
              {state.readiness.storage ? "mounted" : "missing"}
              {state.readiness.storage_range_test ? " · byte range ok" : " · byte range FAILED"}
            </dd>
          </dl>
        )}
      </section>

      <section className="panel" aria-labelledby="scope-heading">
        <h2 id="scope-heading">Build scope</h2>
        <p>
          This build is the Mission 003 foundation. It contains no geographic datasets and no
          published layers, by design.
        </p>
        <h3>Not built yet</h3>
        <ul>
          {NOT_BUILT.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>

      <footer>
        <p className="muted">
          Datasets and layers are gated by licence review. Nothing is published until a curator
          approves it.
        </p>
      </footer>
    </main>
  );
}
