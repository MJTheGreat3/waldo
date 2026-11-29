/**
 * Where to go after signing in. Only same-site paths are allowed, so a crafted
 * link like /login?next=https://evil.example cannot send users elsewhere.
 */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return "/";
  return next;
}
