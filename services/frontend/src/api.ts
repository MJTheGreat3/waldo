// Every API call goes through /api, which nginx (and the Vite dev server)
// forwards to the api service with the prefix removed.
export const API_BASE = "/api";

export type Readiness = { status: string; checks: Record<string, boolean> };

export async function getReadiness(signal?: AbortSignal): Promise<Readiness> {
  const res = await fetch(`${API_BASE}/health/ready`, { signal });
  // 503 still carries the per-check body, so read it either way.
  return (await res.json()) as Readiness;
}
