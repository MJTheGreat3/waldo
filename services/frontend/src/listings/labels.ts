import type { Category, Kind, ListingStatus } from "../api";

// Order matches the api's CATEGORIES.
export const CATEGORIES: { value: Category; label: string }[] = [
  { value: "electronics", label: "Electronics" },
  { value: "id_cards", label: "ID cards" },
  { value: "keys", label: "Keys" },
  { value: "bags", label: "Bags" },
  { value: "clothing", label: "Clothing" },
  { value: "accessories", label: "Accessories" },
  { value: "books", label: "Books" },
  { value: "other", label: "Other" },
];

export const KIND_LABELS: Record<Kind, string> = { lost: "Lost", found: "Found" };

export const STATUS_LABELS: Record<ListingStatus, string> = {
  draft: "Draft",
  active: "Published",
  claim_pending: "Claim pending",
  resolved: "Resolved",
  closed: "Closed",
  hidden: "Hidden",
  removed: "Removed",
};

// Statuses the owner may still edit or withdraw from (the api's EDITABLE).
export const EDITABLE = new Set<ListingStatus>(["draft", "active"]);
// Seen by everyone (the api's PUBLIC).
export const PUBLIC = new Set<ListingStatus>(["active", "claim_pending", "resolved"]);

export function categoryLabel(value: Category): string {
  return CATEGORIES.find((c) => c.value === value)?.label ?? value;
}
