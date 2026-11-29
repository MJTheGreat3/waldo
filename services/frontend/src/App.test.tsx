import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ANONYMOUS, READY, mockApi, renderApp } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

describe("App shell", () => {
  it("renders the home page and the version", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/");
    expect(screen.getByRole("heading", { name: "Waldo" })).toBeInTheDocument();
    expect(screen.getByTestId("version")).toHaveTextContent(/\S/);
    expect(await screen.findByTestId("api-status")).toHaveTextContent("ok");
  });

  it("asks the api through /api", async () => {
    const fetch = mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/");
    await screen.findByText("ok");
    expect(fetch).toHaveBeenCalledWith("/api/health/ready", expect.anything());
  });

  it("shows the api as unavailable when readiness fails", async () => {
    mockApi({ ...ANONYMOUS, "GET /health/ready": { status: 503, body: { status: "unavailable", checks: {} } } });
    renderApp("/");
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
  });

  it("shows the api as unavailable when the request errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("network")));
    renderApp("/");
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
  });

  it("shows a not-found page for unknown paths", () => {
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/no/such/page");
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
