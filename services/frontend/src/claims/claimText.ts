import type { ClaimAction, ClaimRole, ClaimStatus, Kind } from "../api";

/** Statuses as each side would say them. */
export const CLAIM_STATUS_LABELS: Record<ClaimStatus, string> = {
  pending: "Waiting for the owner",
  info_requested: "Question asked",
  accepted: "Accepted",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
  resolved: "Returned",
  closed: "Closed",
};

/** What a claim on this listing says: a found item is claimed by its owner, a lost one by its finder. */
export function claimVerb(listingKind: Kind): string {
  return listingKind === "found" ? "This is mine" : "I found this";
}

export function proofHint(listingKind: Kind): string {
  return listingKind === "found"
    ? "Describe something only the owner would know: a mark, what was inside, a sticker, the lock screen. Only the finder and moderators see this."
    : "Describe the item as you found it, with a detail the owner would recognise, and where it is now. Only the owner and moderators see this.";
}

/** One line on where things stand, from the reader's side. */
export function claimSituation(status: ClaimStatus, role: ClaimRole): string {
  const mine = role === "claimant";
  switch (status) {
    case "pending":
      return mine ? "The listing's owner hasn't answered yet." : "Read the details and decide, or ask a question first.";
    case "info_requested":
      return mine ? "The owner asked you something. Answer below." : "Waiting for an answer to your question.";
    case "accepted":
      return "Accepted. Arrange the hand-over below, then mark the item returned.";
    case "rejected":
      return mine ? "This claim was turned down." : "You turned this claim down.";
    case "withdrawn":
      return mine ? "You withdrew this claim." : "The claimant withdrew this claim.";
    case "resolved":
      return "The item was returned. Nothing more to do.";
    case "closed":
      return "The listing is no longer open, so this claim closed.";
  }
}

export const AUTHOR_LABELS = { claimant: "Claimant", owner: "Listing owner", moderator: "Moderator", deleted: "Deleted user" };

/** Buttons for the actions that need no text (a message is optional with them). */
export const DECISIONS: { action: ClaimAction; label: string; done: string; confirm?: string; danger?: boolean }[] = [
  { action: "accept", label: "Accept", done: "Accepted. The listing is on hold for this claim." },
  { action: "resolve", label: "Mark as returned", done: "Marked as returned.", confirm: "Has the item been handed over?" },
  { action: "reject", label: "Reject", done: "Rejected.", confirm: "Reject this claim?", danger: true },
  { action: "withdraw", label: "Withdraw claim", done: "Withdrawn.", confirm: "Withdraw your claim?", danger: true },
];

/** The text box's purpose, for the action that needs text. */
export const WRITE: Partial<Record<ClaimAction, { label: string; button: string; done: string }>> = {
  ask: { label: "Ask the claimant a question", button: "Send question", done: "Question sent." },
  answer: { label: "Your answer", button: "Send answer", done: "Answer sent." },
  message: { label: "Write a message", button: "Send", done: "Sent." },
};
