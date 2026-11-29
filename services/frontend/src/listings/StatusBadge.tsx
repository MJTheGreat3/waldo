import type { Kind, ListingStatus } from "../api";
import { KIND_LABELS, STATUS_LABELS } from "./labels";

export function StatusBadge({ status }: { status: ListingStatus }) {
  return <span className={`badge badge-${status}`}>{STATUS_LABELS[status]}</span>;
}

export function KindBadge({ kind }: { kind: Kind }) {
  return <span className={`badge badge-${kind}`}>{KIND_LABELS[kind]}</span>;
}
