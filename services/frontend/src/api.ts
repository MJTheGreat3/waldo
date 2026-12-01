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

type RequestOptions = {
  method?: string;
  /** Sent as JSON. */
  body?: unknown;
  /** Sent as multipart/form-data; the browser sets the Content-Type and boundary. */
  form?: FormData;
  signal?: AbortSignal;
};

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method) && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: options.form ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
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
  updateProfile: (display_name: string) =>
    request<SessionInfo>("/auth/me", { method: "PATCH", body: { display_name } }),
  /** Ends every other session; the response carries this browser's new CSRF token. */
  changePassword: (current_password: string, new_password: string) =>
    request<SessionInfo>("/auth/password", { method: "POST", body: { current_password, new_password } }),
  deleteAccount: (password: string) => request<void>("/auth/me", { method: "DELETE", body: { password } }),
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

/** A stored photo. `url` and `thumb_url` are api paths; see photoSrc. */
export type Photo = { id: string; width: number; height: number; url: string; thumb_url: string };

/** An api photo path as an <img> src. Same origin, so the session cookie lets owners see drafts. */
export const photoSrc = (path: string) => `${API_BASE}${path}`;

export type Listing = ListingInput & {
  id: string;
  /** Oldest first. */
  photos: Photo[];
  status: ListingStatus;
  created_at: string;
  updated_at: string;
  published_at: string | null;
  is_owner: boolean;
};

export type Sort = "newest" | "oldest" | "relevance";

/** Query for GET /listings. Dates are ISO 8601 with a timezone. */
export type BrowseParams = {
  q?: string;
  kind?: Kind;
  category?: Category;
  area?: string;
  from?: string;
  to?: string;
  sort?: Sort;
  page?: number;
};

export type ListingResults = { items: Listing[]; total: number; page: number; page_size: number };

export const listings = {
  browse: (params: BrowseParams, signal?: AbortSignal) => {
    const query = new URLSearchParams();
    for (const [name, value] of Object.entries(params)) {
      if (value !== undefined && value !== "") query.set(name, String(value));
    }
    const qs = query.toString();
    return request<ListingResults>(`/listings${qs ? `?${qs}` : ""}`, { signal });
  },
  get: (id: string, signal?: AbortSignal) => request<Listing>(`/listings/${encodeURIComponent(id)}`, { signal }),
  mine: (signal?: AbortSignal) => request<{ items: Listing[] }>("/me/listings", { signal }),
  create: (body: ListingInput) => request<Listing>("/listings", { method: "POST", body }),
  update: (id: string, body: Partial<Omit<ListingInput, "kind">>) =>
    request<Listing>(`/listings/${encodeURIComponent(id)}`, { method: "PATCH", body }),
  publish: (id: string) => request<Listing>(`/listings/${encodeURIComponent(id)}/publish`, { method: "POST" }),
  withdraw: (id: string) => request<Listing>(`/listings/${encodeURIComponent(id)}/withdraw`, { method: "POST" }),
};

export const photos = {
  upload: (listingId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Photo>(`/listings/${encodeURIComponent(listingId)}/photos`, { method: "POST", form });
  },
  remove: (listingId: string, photoId: string) =>
    request<void>(`/listings/${encodeURIComponent(listingId)}/photos/${encodeURIComponent(photoId)}`, {
      method: "DELETE",
    }),
};

export type Band = "high" | "medium" | "low";
export type Verdict = "helpful" | "not_helpful" | "confirmed";
/** Each 0..1. See listings/matchText.ts for how they are put into words. */
export type Signals = { visual: number; category: number; area: number; time: number };

export type Match = {
  id: string;
  band: Band;
  score: number;
  signals: Signals;
  /** The caller's own listing. */
  listing: { id: string; kind: Kind; title: string };
  /** The listing it may be: someone else's, public, with photos. */
  other: Listing;
  feedback: Verdict | null;
  model_version: string;
  updated_at: string;
};

export const matches = {
  mine: (signal?: AbortSignal) => request<{ items: Match[] }>("/me/matches", { signal }),
  forListing: (listingId: string, signal?: AbortSignal) =>
    request<{ items: Match[] }>(`/listings/${encodeURIComponent(listingId)}/matches`, { signal }),
  setFeedback: (matchId: string, verdict: Verdict) =>
    request<void>(`/matches/${encodeURIComponent(matchId)}/feedback`, { method: "PUT", body: { verdict } }),
  clearFeedback: (matchId: string) =>
    request<void>(`/matches/${encodeURIComponent(matchId)}/feedback`, { method: "DELETE" }),
};

export type Notification = {
  id: string;
  kind: "strong_match" | "claim_received" | "claim_update" | "listing_moderated";
  /** The listing it is about: the reader's own, or for a claimant the one claimed. */
  listing: { id: string; kind: Kind; title: string };
  /** For claim notifications. */
  claim_id: string | null;
  created_at: string;
  read: boolean;
};

export type NotificationPage = { items: Notification[]; unread: number };

export const notifications = {
  mine: (signal?: AbortSignal) => request<NotificationPage>("/me/notifications", { signal }),
  /** Marks the given ones read, or all of them without ids. */
  markRead: (ids?: string[]) => request<void>("/me/notifications/read", { method: "POST", body: ids ? { ids } : {} }),
};

export type ClaimStatus = "pending" | "info_requested" | "accepted" | "rejected" | "withdrawn" | "resolved" | "closed";
export type ClaimRole = "claimant" | "owner" | "moderator";
export type ClaimAction = "ask" | "answer" | "accept" | "reject" | "withdraw" | "resolve" | "message";

export type ClaimSummary = {
  id: string;
  status: ClaimStatus;
  /** The reader's part in it. */
  role: ClaimRole;
  /** The listing claimed. */
  listing: { id: string; kind: Kind; title: string };
  created_at: string;
  updated_at: string;
};

export type ClaimMessage = {
  id: number;
  author: "claimant" | "owner" | "moderator" | "deleted";
  body: string;
  created_at: string;
};

export type Claim = ClaimSummary & {
  /** Private: only the two sides and moderators ever see it. */
  proof: string;
  claimant_name: string;
  owner_name: string;
  match_id: string | null;
  messages: ClaimMessage[];
  /** What the reader may do next; the api refuses anything else. */
  actions: ClaimAction[];
};

export const claims = {
  create: (listingId: string, proof: string, matchId?: string) =>
    request<Claim>(`/listings/${encodeURIComponent(listingId)}/claims`, {
      method: "POST",
      body: matchId ? { proof, match_id: matchId } : { proof },
    }),
  mine: (signal?: AbortSignal) => request<{ items: ClaimSummary[] }>("/me/claims", { signal }),
  get: (id: string, signal?: AbortSignal) => request<Claim>(`/claims/${encodeURIComponent(id)}`, { signal }),
  act: (id: string, action: ClaimAction, message?: string) =>
    request<Claim>(`/claims/${encodeURIComponent(id)}/${action}`, {
      method: "POST",
      body: message ? { message } : {},
    }),
};

export type ReportReason = "suspicious" | "inappropriate" | "duplicate" | "incorrect" | "other";
export type Report = { id: string; reason: ReportReason; details: string | null; created_at: string };

export const reports = {
  create: (listingId: string, reason: ReportReason, details?: string) =>
    request<Report>(`/listings/${encodeURIComponent(listingId)}/reports`, {
      method: "POST",
      body: details ? { reason, details } : { reason },
    }),
};

export type QueueItem = {
  listing: Listing;
  owner: { id: string; display_name: string; status: "active" | "suspended"; role: string };
  /** Open reports, oldest first. Reporters are never named. */
  reports: Report[];
};

export type ListingModeration = "hide" | "restore" | "remove";

export type AuditEvent = {
  id: number;
  actor: string;
  action: string;
  target_type: "listing" | "claim" | "user" | string;
  target_id: string;
  details: Record<string, unknown>;
  created_at: string;
};

const noteBody = (note?: string) => (note ? { note } : {});

export const moderation = {
  queue: (signal?: AbortSignal) => request<{ items: QueueItem[] }>("/moderation/reports", { signal }),
  act: (listingId: string, action: ListingModeration, note?: string) =>
    request<Listing>(`/moderation/listings/${encodeURIComponent(listingId)}/${action}`, {
      method: "POST",
      body: noteBody(note),
    }),
  dismiss: (listingId: string, note?: string) =>
    request<{ dismissed: number }>(`/moderation/listings/${encodeURIComponent(listingId)}/dismiss`, {
      method: "POST",
      body: noteBody(note),
    }),
  setUser: (userId: string, action: "suspend" | "reinstate", note?: string) =>
    request<void>(`/moderation/users/${encodeURIComponent(userId)}/${action}`, { method: "POST", body: noteBody(note) }),
  audit: (targetId?: string, signal?: AbortSignal) =>
    request<{ items: AuditEvent[] }>(
      `/moderation/audit${targetId ? `?target_id=${encodeURIComponent(targetId)}` : ""}`,
      { signal },
    ),
};

export type AppSetting = {
  key: string;
  label: string;
  help: string;
  kind: "float" | "int";
  minimum: number;
  maximum: number;
  value: number;
  default: number;
  /** An admin has overridden the default. */
  changed: boolean;
};

export type AdminUser = { id: string; email: string; display_name: string; role: string; status: string };

export const admin = {
  settings: (signal?: AbortSignal) => request<{ items: AppSetting[] }>("/admin/settings", { signal }),
  saveSettings: (values: Record<string, number>) =>
    request<{ items: AppSetting[] }>("/admin/settings", { method: "PUT", body: { values } }),
  findUser: (email: string) => request<AdminUser>("/admin/users/find", { method: "POST", body: { email } }),
  setRole: (userId: string, role: "user" | "moderator") =>
    request<AdminUser>(`/admin/users/${encodeURIComponent(userId)}/role`, { method: "POST", body: { role } }),
};
