import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";

type Reply = { status?: number; body?: unknown; headers?: Record<string, string> };
type Handler = Reply | ((init: RequestInit) => Reply);

/**
 * Replace fetch with a fake api. Routes are "METHOD /path" (without /api), with
 * or without a query string;
 * anything unlisted answers 404. Returns the mock to inspect calls.
 */
export function mockApi(routes: Record<string, Handler>) {
  const mock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === "string" ? input : input.toString();
    const key = `${init.method ?? "GET"} ${url.replace(/^\/api/, "")}`;
    // A route without a query string answers for any query on that path.
    const handler = routes[key] ?? routes[key.split("?")[0]];
    const reply = typeof handler === "function" ? handler(init) : (handler ?? { status: 404, body: { detail: "Not Found" } });
    const status = reply.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(reply.body ?? {}), {
      status,
      headers: { "Content-Type": "application/json", ...reply.headers },
    });
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

export const READY = { "GET /health/ready": { body: { status: "ok", checks: {} } } };
export const ANONYMOUS = { "GET /auth/me": { status: 401, body: { detail: "Not signed in" } } };
export const ALICE = { id: "1", email: "alice@example.com", display_name: "Alice", role: "user" };
export const SIGNED_IN = { "GET /auth/me": { body: { user: ALICE, csrf_token: "csrf-1" } } };

export function renderApp(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

/** The headers of the first call to an api route. */
export function headersOf(mock: ReturnType<typeof mockApi>, method: string, path: string) {
  const call = mock.mock.calls.find(([url, init]) => url === `/api${path}` && (init?.method ?? "GET") === method);
  return (call?.[1]?.headers ?? {}) as Record<string, string>;
}
