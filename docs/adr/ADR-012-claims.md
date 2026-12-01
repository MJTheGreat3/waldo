# ADR-012: Claims with private proof, enforced by status checks in the database

- Status: accepted
- Date: 2026-12-01

## Context

P2b's first part is the claim and return workflow (SRS 4.3, FR-018 to FR-021). Someone who believes a listing is theirs, or who found what a lost listing describes, sends the owner private proof. The owner asks questions, accepts or rejects, and once the item is handed over the listing is resolved. The proof must stay private (NFR-010), nobody else may act on someone's claim (NFR-008, AC-09), and decisions must leave an audit record (FR-024). The listing lifecycle (SRS 4.2) already has `claim_pending` and `resolved`, waiting for this.

## Decision

**A claim is a row with a status and a private thread.**
- `claims` holds the listing, the claimant, an optional match that led to it, the proof (20 to 2000 characters) and a status.
- `claim_messages` is the thread of questions, answers and arrangements for the hand-over. Because messages go through the platform, no email or phone number is shown to the other side (NFR-009), as SRS 4.3 step 5 asks.

**Statuses** (`app/claims/rules.py`, a pure module like the listing lifecycle):

| Action | From | To | Who | Listing |
|---|---|---|---|---|
| ask | pending | info_requested | owner, with a question | |
| answer | info_requested | pending | claimant, with an answer | |
| accept | pending, info_requested | accepted | owner | active → claim_pending |
| reject | any open | rejected | owner or moderator | claim_pending → active, if it was accepted |
| withdraw | any open | withdrawn | claimant | claim_pending → active, if it was accepted |
| resolve | accepted | resolved | owner or claimant | claim_pending → resolved; other open claims close |
| message | any open | same | owner or claimant | |

- **Many claims, one accepted.** Several people may claim a listing at once; the owner compares them. Accepting one puts the listing on hold (`claim_pending`), which stops new claims and further acceptances. If the accepted claim fails, the listing is active again and the others are still waiting.
- **Either side confirms the return.** The finder or the owner of the item may mark it returned, since either can be the one who is sure. The other gets a notification.
- **Moderators can intervene, not decide.** They can read any claim and reject one (fraud, abuse), but only the owner can accept. Admins have no access: the SRS says they should not routinely see user content.
- Withdrawing a listing closes its open claims. Deleting an account deletes its claims, and a listing one of them held goes back to active.

**Visibility.** Only the claimant, the listing's owner and moderators can see a claim. Everyone else gets 404 for the claim and for every action on it, so they cannot tell it exists. A moderator opening a claim is recorded as `claim.view`. The response lists the caller's allowed next actions, so the UI never offers one the api would refuse.

**The database holds the rules a race could break.**
- A partial unique index allows one open claim per claimant per listing.
- Another allows one accepted claim per listing.
- A change updates the claim and the listing only if they are still in the status the route checked (`UPDATE … WHERE status = :seen`), all in one transaction with the messages, the notifications and the audit event. If two owners' tabs accept two claims at once, one gets 409 and nothing of its change is kept.

**Audit trail** (`audit_events`):
- **What is recorded:** claim creation and every decision (accept, reject, withdraw, resolve), plus moderator views.
- **Fields:** actor, action, target type and id, and small details (the actor's role and the statuses).
- **Not recorded:** claim text and contact details.
- **Lifetime:** the target has no foreign key, so a record outlives what it describes. A deleted actor becomes NULL, which keeps the record without the person (SRS 6.4).
- **Later use:** moderation actions in the next part of P2b go in the same table.

**Notifications.**
- A new claim notifies the owner (`claim_received`).
- Every later change notifies the other side (`claim_update`); a moderator's rejection notifies both.
- They use the existing inbox (FR-025), which already has read state.
- Claims are limited to 10 an hour per user, since each one interrupts someone.

## Alternatives considered

- **The first claim locks the listing.** Simpler, but one false claim would block the real owner until the finder rejected it.
- **Exchange contact details on acceptance.** It is the obvious next step, but it publishes personal data the SRS keeps private by default. The thread does the same job, and the two can share details there if they choose.
- **A generic state machine library.** Two small tables of transitions are easier to read and test than a dependency.
- **Audit by database triggers.** It would catch every change, but a trigger cannot know the actor's role or why something happened, so the api writes the record with that context.

## Consequences

- Claim rules exist in two places, the rules module and the partial indexes. The integration tests check both against Postgres.
- The listing's `resolve` transition is now made only by the claim flow, so an owner can no longer resolve a listing without a claim. Closing a listing without a claim is still `withdraw`.
- Notifications are no longer written only by the worker: the api writes the claim ones.
