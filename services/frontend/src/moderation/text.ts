import type { ReportReason } from "../api";

export const REASONS: { value: ReportReason; label: string }[] = [
  { value: "suspicious", label: "Suspicious or a scam" },
  { value: "inappropriate", label: "Inappropriate content" },
  { value: "duplicate", label: "A duplicate of another listing" },
  { value: "incorrect", label: "Wrong or misleading details" },
  { value: "other", label: "Something else" },
];

export const reasonLabel = (r: ReportReason) => REASONS.find((x) => x.value === r)?.label ?? r;

/** Audit actions in words, for moderators reading the trail. */
export const ACTION_LABELS: Record<string, string> = {
  "listing.hide": "Hid a listing",
  "listing.restore": "Restored a listing",
  "listing.remove": "Removed a listing",
  "report.dismiss": "Dismissed reports",
  "user.suspend": "Suspended an account",
  "user.reinstate": "Reinstated an account",
  "claim.create": "Sent a claim",
  "claim.accept": "Accepted a claim",
  "claim.reject": "Rejected a claim",
  "claim.withdraw": "Withdrew a claim",
  "claim.resolve": "Marked a claim returned",
  "claim.view": "Opened a claim as moderator",
};

export const isModerator = (role: string | undefined) => role === "moderator";
