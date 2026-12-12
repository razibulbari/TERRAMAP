import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

function mockFetch(handler: (url: string) => Response) {
  vi.stubGlobal("fetch", vi.fn((input: string) => Promise.resolve(handler(input))));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("App", () => {
  it("shows the scope statement and the not-built list", () => {
    mockFetch(() => new Response("{}", { status: 500 }));
    render(<App />);
    expect(screen.getByText(/no geographic datasets and no published layers/i)).toBeInTheDocument();
    expect(screen.getByText(/Map layers and tiles/)).toBeInTheDocument();
  });

  it("reports a healthy backend", async () => {
    mockFetch((url) => {
      if (url.endsWith("/version")) {
        return new Response(
          JSON.stringify({ app: "0.1.0", environment: "local", api: "/api/v1" }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({
          db: true,
          storage: true,
          cache: true,
          storage_range_test: true,
          status: "ready",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    render(<App />);
    await waitFor(() => expect(screen.getByText("0.1.0")).toBeInTheDocument());
    expect(screen.getByText(/byte range ok/)).toBeInTheDocument();
  });

  it("shows an offline message when the API fails", async () => {
    mockFetch(() => new Response("boom", { status: 503 }));
    render(<App />);
    await waitFor(() => expect(screen.getByText(/API not reachable/)).toBeInTheDocument());
  });
});
