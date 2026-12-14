import { useEffect, useState } from "react";

import { AdminPage } from "../features/admin/AdminPage";
import { LoginPage } from "../features/auth/LoginPage";
import { CataloguePage } from "../features/catalogue/CataloguePage";
import { CurationPage } from "../features/curation/CurationPage";
import { MapWorkspace } from "../features/map/MapWorkspace";
import { DemoPage } from "../features/demo/DemoPage";
import { OverviewPage } from "../features/overview/OverviewPage";
import { PlaceholderPage } from "../features/placeholder/PlaceholderPage";
import { ProcessingPage } from "../features/processing/ProcessingPage";
import { RegionsPage } from "../features/regions/RegionsPage";
import { VersionsPage } from "../features/versions/VersionsPage";
import { VectorPage } from "../features/vector/VectorPage";
import { AuthProvider, useAuth } from "./AuthProvider";
import { useTheme } from "./theme";

type SectionId =
  | "overview"
  | "map"
  | "demo"
  | "catalogue"
  | "regions"
  | "curation"
  | "processing"
  | "vector"
  | "versions"
  | "analysis"
  | "admin";

const SECTIONS: { id: SectionId; label: string; group: string; curatorOnly?: boolean }[] = [
  { id: "overview", label: "Overview", group: "Platform" },
  { id: "map", label: "Map Explorer", group: "Platform" },
  { id: "demo", label: "Synthetic GIS Demo", group: "Platform" },
  { id: "catalogue", label: "Data Catalogue", group: "Data" },
  { id: "regions", label: "Regions", group: "Data" },
  { id: "curation", label: "Curation", group: "Work", curatorOnly: true },
  { id: "processing", label: "Processing", group: "Work" },
  { id: "vector", label: "Vector Processing", group: "Work" },
  { id: "versions", label: "Versions", group: "Work", curatorOnly: true },
  { id: "analysis", label: "Analysis Studio", group: "Work" },
  { id: "admin", label: "Administration", group: "Work" },
];

function isCurator(roles: string[]): boolean {
  return roles.includes("curator") || roles.includes("admin");
}

function currentSection(allowed: { id: SectionId }[]): SectionId {
  const hash = window.location.hash.replace("#", "");
  const found = allowed.find((section) => section.id === hash);
  return found ? found.id : "overview";
}

export function App() {
  return (
    <AuthProvider>
      <Shell />
    </AuthProvider>
  );
}

function Shell() {
  const { state, logout } = useAuth();
  const { theme, toggle } = useTheme();
  const [section, setSection] = useState<SectionId>("overview");

  const roles = state.status === "authenticated" ? state.actor.roles : [];
  const visibleSections = SECTIONS.filter(
    (item) => !item.curatorOnly || isCurator(roles),
  );

  useEffect(() => {
    const sync = () => setSection(currentSection(visibleSections));
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [state.status, roles.join(",")]);

  if (state.status === "loading") {
    return (
      <main className="splash" id="main">
        <p className="brand__mark">TERRAMAP</p>
        <p role="status" aria-live="polite">
          Checking session…
        </p>
      </main>
    );
  }

  if (state.status === "anonymous") {
    return <LoginPage />;
  }

  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="sidebar">
        <div className="brand">
          <p className="brand__mark">TERRAMAP</p>
          <p className="brand__sub">Khulna District</p>
        </div>
        <nav aria-label="Main">
          {["Platform", "Data", "Work"].map((group) => (
            <div key={group} className="nav-group">
              <p className="nav-group__label">{group}</p>
              <ul>
                {visibleSections
                  .filter((item) => item.group === group)
                  .map((item) => (
                    <li key={item.id}>
                      <a
                        href={`#${item.id}`}
                        aria-current={section === item.id ? "page" : undefined}
                        className={section === item.id ? "is-active" : undefined}
                      >
                        {item.label}
                      </a>
                    </li>
                  ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="sidebar__footer">
          <p className="muted">{state.actor.email}</p>
          <p className="muted">{state.actor.roles.join(", ") || "no role"}</p>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <p className="topbar__title">
            {visibleSections.find((item) => item.id === section)?.label}
          </p>
          <div className="topbar__actions">
            <button
              className="button button--ghost"
              onClick={toggle}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? "Light" : "Dark"}
            </button>
            <button className="button button--ghost" onClick={() => void logout()}>
              Sign out
            </button>
          </div>
        </header>

        <main id="main" className="content">
          {section === "overview" ? <OverviewPage /> : null}
          {section === "catalogue" ? <CataloguePage /> : null}
          {section === "regions" ? <RegionsPage /> : null}
          {section === "curation" ? <CurationPage /> : null}
          {section === "processing" ? <ProcessingPage /> : null}
          {section === "vector" ? <VectorPage /> : null}
          {section === "versions" ? <VersionsPage /> : null}
          {section === "admin" ? <AdminPage /> : null}
          {section === "map" ? <MapWorkspace /> : null}
          {section === "demo" ? <DemoPage /> : null}
          {section === "analysis" ? (
            <PlaceholderPage
              title="Analysis Studio"
              lead="Zonal statistics, area and length, and change detection in a named projected CRS."
              status="Coming soon. The API contract exists; the endpoints are not implemented."
              items={[
                "Analysis must run in the region analysis CRS (EPSG:32645 for Khulna), never in WGS84.",
                "Vertical datum conversion stays disabled until a PROJ grid is verified.",
                "Results will state the CRS and datum used, and the delta-terrain caution flag.",
              ]}
            />
          ) : null}
        </main>
      </div>
    </div>
  );
}
