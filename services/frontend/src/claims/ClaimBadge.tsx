import type { ClaimStatus } from "../api";
import { CLAIM_STATUS_LABELS } from "./claimText";

export function ClaimBadge({ status }: { status: ClaimStatus }) {
  return <span className={`badge badge-claim-${status}`}>{CLAIM_STATUS_LABELS[status]}</span>;
}
