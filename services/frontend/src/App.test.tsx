import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function mockReadiness(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("App shell", () => {
  it("renders the home page and the version", async () => {
    mockReadiness(200, { status: "ok", checks: {} });
    renderAt("/");
    expect(screen.getByRole("heading", { name: "Waldo" })).toBeInTheDocument();
    expect(screen.getByTestId("version")).toHaveTextContent(/\S/);
    expect(await screen.findByText("ok")).toBeInTheDocument();
  });

  it("asks the api through /api", async () => {
    mockReadiness(200, { status: "ok", checks: {} });
    renderAt("/");
    await screen.findByText("ok");
    expect(fetch).toHaveBeenCalledWith("/api/health/ready", expect.anything());
  });

  it("shows the api as unavailable when readiness fails", async () => {
    mockReadiness(503, { status: "unavailable", checks: { postgres: false } });
    renderAt("/");
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
  });

  it("shows the api as unavailable when the request errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    renderAt("/");
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
  });

  it("shows a not-found page for unknown paths", () => {
    mockReadiness(200, { status: "ok", checks: {} });
    renderAt("/no/such/page");
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
