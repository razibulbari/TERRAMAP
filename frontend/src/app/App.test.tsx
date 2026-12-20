import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

type Handler = (url: string, init?: RequestInit) => Response | undefined;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockApi(handler: Handler) {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init?: RequestInit) => {
      const url = String(input);
      const response = handler(url, init);
      if (response) return Promise.resolve(response);
      if (url.endsWith("/auth/me")) {
        return Promise.resolve(json({ detail: "authentication required", code: "UNAUTHENTICATED" }, 401));
      }
      return Promise.resolve(json({ detail: "not found", code: "NOT_FOUND" }, 404));
    }),
  );
}

const ACTOR = { id: "u1", email: "analyst@terramap.local", roles: ["analyst"], is_service: false };

beforeEach(() => {
  window.location.hash = "";
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("authentication gate", () => {
  it("shows the sign-in form when there is no session", async () => {
    mockApi(() => undefined);
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByText(/no self-registration/i)).toBeInTheDocument();
  });

  it("signs in and shows the dashboard", async () => {
    let signedIn = false;
    mockApi((url, init) => {
      if (url.endsWith("/auth/login") && init?.method === "POST") {
        signedIn = true;
        return json({ actor: ACTOR, expires_at: "2026-12-12T12:00:00Z" });
      }
      if (url.endsWith("/auth/me")) {
        return signedIn
          ? json(ACTOR)
          : json({ detail: "authentication required", code: "UNAUTHENTICATED" }, 401);
      }
      if (url.endsWith("/version")) return json({ app: "0.1.0", environment: "local", api: "/api/v1" });
      if (url.endsWith("/ready")) {
        return json({ db: true, storage: true, cache: true, storage_range_test: true, status: "ready" });
      }
      if (url.includes("/datasets")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      if (url.includes("/regions")) return json({ items: [], next_cursor: null, total_estimate: 17 });
      return undefined;
    });

    render(<App />);
    const email = await screen.findByLabelText("Email");
    const password = screen.getByLabelText("Password");
    fireEvent.change(email, { target: { value: "analyst@terramap.local" } });
    fireEvent.change(password, { target: { value: "secret password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(await screen.findByText("0.1.0")).toBeInTheDocument();
    expect(screen.getByText("17")).toBeInTheDocument();
  });
});

describe("overview honesty", () => {
  it("marks missing API values as unavailable, not zero", async () => {
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      return json({ detail: "boom", code: "INTERNAL_ERROR" }, 500);
    });

    render(<App />);
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("Unavailable").length).toBeGreaterThan(0));
    expect(screen.getByText(/Partial failures/)).toBeInTheDocument();
  });

  it("explains an empty catalogue instead of showing a fake count", async () => {
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      if (url.endsWith("/version")) return json({ app: "0.1.0", environment: "local", api: "/api/v1" });
      if (url.endsWith("/ready")) {
        return json({ db: true, storage: true, cache: true, storage_range_test: true, status: "ready" });
      }
      if (url.includes("/datasets")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      if (url.includes("/regions")) return json({ items: [], next_cursor: null, total_estimate: 17 });
      return undefined;
    });

    render(<App />);
    expect(await screen.findByText(/catalogue is empty for this account/i)).toBeInTheDocument();
  });
});

describe("catalogue", () => {
  it("renders rows from the API and an honest empty state", async () => {
    window.location.hash = "#catalogue";
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      if (url.includes("/datasets")) {
        return json({
          items: [
            {
              slug: "env-02-esa-worldcover",
              title: "ESA WorldCover 10 m land cover",
              domain: "environmental",
              legacy_code: "ENV-02",
              publisher: { name: "European Space Agency", acronym: "ESA", url: null },
              license: {
                code: "CC-BY-4.0",
                name: "Creative Commons Attribution 4.0",
                url: null,
                attribution_required: true,
                review_status: "approved",
              },
              current_version: "2021-v200",
              access_route: "open",
              updated_at: "2026-12-12T00:00:00Z",
            },
          ],
          next_cursor: null,
          total_estimate: 1,
        });
      }
      return undefined;
    });

    render(<App />);
    expect(await screen.findByText("ESA WorldCover 10 m land cover")).toBeInTheDocument();
    expect(screen.getByText("CC-BY-4.0")).toBeInTheDocument();
    expect(screen.getAllByText("Open download").length).toBeGreaterThan(0);
  });

  it("opens a detail view with versions, CRS, licence and provenance", async () => {
    window.location.hash = "#catalogue";
    const summary = {
      slug: "env-02-esa-worldcover",
      title: "ESA WorldCover 10 m land cover",
      domain: "environmental",
      legacy_code: "ENV-02",
      publisher: { name: "European Space Agency", acronym: "ESA", url: null },
      license: {
        code: "CC-BY-4.0",
        name: "Creative Commons Attribution 4.0",
        url: null,
        attribution_required: true,
        review_status: "approved",
      },
      current_version: "2021-v200",
      access_route: "open",
      updated_at: "2026-12-12T00:00:00Z",
    };
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      if (url.includes("/datasets/")) {
        return json({
          ...summary,
          description: "Global land cover at 10 m, 2021 epoch.",
          status: "draft",
          regions: ["Khulna District"],
          versions: [
            {
              label: "2021-v200",
              status: "validated",
              observation_start: "2021-01-01",
              observation_end: "2021-12-31",
              observation_precision: "year",
              publication_date: "2022-10-24",
              publication_precision: "day",
              crs: "EPSG:4326",
              axis_order: "lat,lon",
              vertical_datum: "not applicable",
              resolution_text: "10 m",
              native_resolution_m: 10,
              access_route: "open",
              delta_terrain_caution: false,
              quality_summary: null,
            },
          ],
        });
      }
      if (url.includes("/datasets")) {
        return json({ items: [summary], next_cursor: null, total_estimate: 1 });
      }
      return undefined;
    });

    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", { name: "ESA WorldCover 10 m land cover" }),
    );

    expect(await screen.findByRole("heading", { name: "Dataset detail" })).toBeInTheDocument();
    expect(
      await screen.findByRole("table", { name: "Versions of ESA WorldCover 10 m land cover" }),
    ).toBeInTheDocument();
    expect(screen.getByText("validated")).toBeInTheDocument();
    expect(screen.getByText("EPSG:4326")).toBeInTheDocument();
    expect(screen.getByText("10 m")).toBeInTheDocument();
    expect(screen.getByText("not applicable")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Provenance" })).toBeInTheDocument();
  });

  it("shows the empty state when nothing is visible", async () => {
    window.location.hash = "#catalogue";
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      if (url.includes("/datasets")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      return undefined;
    });

    render(<App />);
    expect(await screen.findByText("No datasets are visible")).toBeInTheDocument();
  });
});

describe("curation", () => {
  const LICENCE = {
    code: "SYNTH-DEV-FIXTURE-1.0",
    name: "Synthetic fixture licence",
    url: null,
    review_status: "unreviewed",
    attribution_required: false,
    share_alike: false,
    reviewed_at: null,
    datasets: 1,
    permissions: [
      { action: "internal_view", allowed: false, condition_text: null, decided_at: null },
      { action: "public_view", allowed: false, condition_text: null, decided_at: null },
    ],
  };

  function curationMock() {
    const calls: { url: string; init?: RequestInit }[] = [];
    mockApi((url, init) => {
      if (url.endsWith("/auth/me")) return json({ ...ACTOR, roles: ["curator"] });
      if (url.endsWith("/curation/licences")) return json([LICENCE]);
      if (url.endsWith("/temporal/pilot-candidates")) return json([]);
      if (url.endsWith("/curation/datasets")) {
        return json([
          {
            slug: "syn-01-dev-fixture",
            title: "SYNTHETIC FIXTURE - curation pipeline test record",
            domain: "physical",
            legacy_code: "SYN-01",
            dataset_status: "active",
            licence_code: LICENCE.code,
            licence_review_status: "unreviewed",
            versions: [
              {
                label: "dev-0001",
                status: "draft",
                access_route: "view_only",
                crs: "EPSG:32645",
                vertical_datum: "UNKNOWN",
                resolution_text: null,
                publication_date: null,
                observation_start: null,
              },
            ],
          },
        ]);
      }
      calls.push({ url, init });
      return undefined;
    });
    return calls;
  }

  it("is offered to a curator and not to a viewer", async () => {
    window.location.hash = "#curation";
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json({ ...ACTOR, roles: ["viewer"] });
      if (url.includes("/datasets")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      if (url.includes("/regions")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      return undefined;
    });

    render(<App />);
    await screen.findByRole("heading", { name: "Overview" });
    expect(screen.queryByRole("link", { name: "Curation" })).not.toBeInTheDocument();
  });

  it("lists licences and blocks a decision until a note is written", async () => {
    window.location.hash = "#curation";
    const calls = curationMock();

    render(<App />);
    expect(await screen.findByRole("heading", { name: "Curation" })).toBeInTheDocument();
    expect((await screen.findAllByText("SYNTH-DEV-FIXTURE-1.0")).length).toBeGreaterThan(0);

    const approve = screen.getByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();

    fireEvent.change(screen.getByRole("textbox", { name: /^Note/i }), {
      target: { value: "Fixture licence reviewed; internal use only." },
    });
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(calls.some((call) => call.url.includes("/curation/licences/"))).toBe(true),
    );
    expect(calls.at(-1)?.init?.method).toBe("POST");
  });
});

describe("theme", () => {
  it("toggles the document theme", async () => {
    mockApi((url) => {
      if (url.endsWith("/auth/me")) return json(ACTOR);
      if (url.endsWith("/version")) return json({ app: "0.1.0", environment: "local", api: "/api/v1" });
      if (url.endsWith("/ready")) {
        return json({ db: true, storage: true, cache: true, storage_range_test: true, status: "ready" });
      }
      if (url.includes("/datasets")) return json({ items: [], next_cursor: null, total_estimate: 0 });
      if (url.includes("/regions")) return json({ items: [], next_cursor: null, total_estimate: 17 });
      return undefined;
    });

    render(<App />);
    const toggle = await screen.findByRole("button", { name: /switch to (light|dark) theme/i });
    const before = document.documentElement.dataset.theme;
    toggle.click();
    await waitFor(() => expect(document.documentElement.dataset.theme).not.toBe(before));
  });
});
