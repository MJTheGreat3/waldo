import type { BrowseParams, Category, Kind, Sort } from "../api";
import { CATEGORIES } from "./labels";

/** What the browse page's URL says, as the form shows it. Dates are YYYY-MM-DD. */
export type Filters = {
  q: string;
  kind: Kind | "";
  category: Category | "";
  area: string;
  from: string;
  to: string;
  sort: Sort | "";
  page: number;
};

export const NO_FILTERS: Filters = { q: "", kind: "", category: "", area: "", from: "", to: "", sort: "", page: 1 };

const KINDS: readonly string[] = ["lost", "found"];
const SORTS: readonly string[] = ["newest", "oldest", "relevance"];
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** Read filters from the URL, dropping anything that isn't valid. */
export function readFilters(params: URLSearchParams): Filters {
  const get = (name: string) => params.get(name)?.trim() ?? "";
  const pick = <T extends string>(name: string, allowed: readonly string[]) =>
    (allowed.includes(get(name)) ? get(name) : "") as T | "";
  const day = (name: string) => (DAY.test(get(name)) ? get(name) : "");
  const page = Number.parseInt(get("page"), 10);
  return {
    q: get("q"),
    kind: pick<Kind>("kind", KINDS),
    category: pick<Category>("category", CATEGORIES.map((c) => c.value)),
    area: get("area"),
    from: day("from"),
    to: day("to"),
    sort: pick<Sort>("sort", SORTS),
    page: Number.isFinite(page) && page > 1 ? page : 1,
  };
}

/** Filters as a URL query, leaving out empty values and page 1. */
export function toSearchParams(filters: Filters): URLSearchParams {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) {
    if (name === "page" ? value !== 1 : value !== "") params.set(name, String(value));
  }
  return params;
}

/** True when anything narrows the results; sort and page don't. */
export function isFiltered(filters: Filters): boolean {
  return Boolean(filters.q || filters.kind || filters.category || filters.area || filters.from || filters.to);
}

/** A date range that ends before it starts, or null when the range is fine. */
export function rangeError(filters: Filters): string | null {
  return filters.from && filters.to && filters.from > filters.to
    ? "The first date must be on or before the second."
    : null;
}

/**
 * Filters as the api wants them. A day becomes the start or end of that day in
 * the browser's timezone, so "lost on 12 Nov" means 12 Nov where the user is.
 */
export function toBrowseParams(filters: Filters): BrowseParams {
  const params: BrowseParams = {};
  if (filters.q) params.q = filters.q;
  if (filters.kind) params.kind = filters.kind;
  if (filters.category) params.category = filters.category;
  if (filters.area) params.area = filters.area;
  if (filters.from) params.from = new Date(`${filters.from}T00:00:00`).toISOString();
  if (filters.to) params.to = new Date(`${filters.to}T23:59:59.999`).toISOString();
  if (filters.sort) params.sort = filters.sort;
  if (filters.page > 1) params.page = filters.page;
  return params;
}
