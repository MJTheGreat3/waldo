// <input type="datetime-local"> works in the browser's local time without a
// timezone; the api wants ISO 8601 with one. These convert between the two.

const pad = (n: number) => String(n).padStart(2, "0");

/** A Date as the "YYYY-MM-DDTHH:mm" value a datetime-local input expects. */
export function toLocalInput(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** A datetime-local value as an ISO string in UTC, or null if it isn't a date. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

const DATE_TIME: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" };

/** "12 Nov 2026, 14:00", or a range when the two ends differ. */
export function formatRange(fromIso: string, toIso: string): string {
  const from = new Date(fromIso);
  const to = new Date(toIso);
  const fmt = new Intl.DateTimeFormat(undefined, DATE_TIME);
  if (from.getTime() === to.getTime()) return fmt.format(from);
  return fmt.formatRange(from, to);
}

export function formatDate(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso));
}

/** "12 Nov 2026", or "12–14 Nov 2026" when the range spans days. */
export function formatDayRange(fromIso: string, toIso: string): string {
  const fmt = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" });
  const from = new Date(fromIso);
  const to = new Date(toIso);
  return fmt.format(from) === fmt.format(to) ? fmt.format(from) : fmt.formatRange(from, to);
}
