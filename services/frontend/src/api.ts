// Every API call goes through /api, which nginx (and the Vite dev server)
// forwards to the api service with the prefix removed.
export const API_BASE = "/api";

export type Readiness = { status: string; checks: Record<string, boolean> };

export type User = { id: string; email: string; display_name: string; role: string };
export type SessionInfo = { user: User; csrf_token: string };

/** An error response from the api, with its status and a readable message. */
export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  fields: Record<string, string>;

  constructor(status: number, message: string, fields: Record<string, string> = {}, retryAfter?: number) {
    super(message);
    this.status = status;
    this.fields = fields;
    this.retryAfter = retryAfter;
  }
}

// The session's CSRF token, kept in memory only. The api returns it on login,
// register and /auth/me; every state-changing request sends it back.
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null) {
  csrfToken = token;
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

type Detail = string | { loc?: (string | number)[]; msg?: string }[];

async function toError(res: Response): Promise<ApiError> {
  let detail: Detail | undefined;
  try {
    detail = ((await res.json()) as { detail?: Detail }).detail;
  } catch {
    // Not JSON (a proxy error page, for example).
  }
  const retry = res.headers.get("Retry-After");
  const retryAfter = retry ? Number(retry) : undefined;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: one message per field.
    const fields: Record<string, string> = {};
    for (const item of detail) {
      const field = String(item.loc?.[item.loc.length - 1] ?? "form");
      // Pydantic prefixes messages from custom validators with "Value error, ".
      fields[field] = (item.msg ?? "Invalid value").replace(/^Value error, /, "");
    }
    return new ApiError(res.status, "Please check the highlighted fields.", fields, retryAfter);
  }
  const message = detail ?? (res.status >= 500 ? "The server had a problem. Try again." : res.statusText);
  return new ApiError(res.status, message, {}, retryAfter);
}

export async function request<T>(path: string, options: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method) && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    credentials: "same-origin",
    signal: options.signal,
  });
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export async function getReadiness(signal?: AbortSignal): Promise<Readiness> {
  const res = await fetch(`${API_BASE}/health/ready`, { signal });
  // 503 still carries the per-check body, so read it either way.
  return (await res.json()) as Readiness;
}

export const auth = {
  me: (signal?: AbortSignal) => request<SessionInfo>("/auth/me", { signal }),
  login: (email: string, password: string) =>
    request<SessionInfo>("/auth/login", { method: "POST", body: { email, password } }),
  register: (email: string, password: string, display_name: string) =>
    request<SessionInfo>("/auth/register", { method: "POST", body: { email, password, display_name } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
};

export type Kind = "lost" | "found";
export type Category =
  | "electronics"
  | "id_cards"
  | "keys"
  | "bags"
  | "clothing"
  | "accessories"
  | "books"
  | "other";
export type ListingStatus = "draft" | "active" | "claim_pending" | "resolved" | "closed" | "hidden" | "removed";

/** The fields an owner writes. Dates are ISO 8601 strings with a timezone. */
export type ListingInput = {
  kind: Kind;
  title: string;
  description: string;
  category: Category;
  area: string;
  occurred_from: string;
  occurred_to: string;
};

export type Listing = ListingInput & {
  id: string;
  owner_id: string;
  status: ListingStatus;
  created_at: string;
  updated_at: string;
  published_at: string | null;
  is_owner: boolean;
};

export const listings = {
  get: (id: string, signal?: AbortSignal) => request<Listing>(`/listings/${encodeURIComponent(id)}`, { signal }),
  mine: (signal?: AbortSignal) => request<{ items: Listing[] }>("/me/listings", { signal }),
  create: (body: ListingInput) => request<Listing>("/listings", { method: "POST", body }),
  update: (id: string, body: Partial<Omit<ListingInput, "kind">>) =>
    request<Listing>(`/listings/${encodeURIComponent(id)}`, { method: "PATCH", body }),
  publish: (id: string) => request<Listing>(`/listings/${encodeURIComponent(id)}/publish`, { method: "POST" }),
  withdraw: (id: string) => request<Listing>(`/listings/${encodeURIComponent(id)}/withdraw`, { method: "POST" }),
};
