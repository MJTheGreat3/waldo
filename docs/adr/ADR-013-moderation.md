# ADR-013: Reports, a moderation queue per listing, and suspension

- Status: accepted
- Date: 2026-12-01

## Context

P2b's second part is moderation (FR-022 to FR-024, AC-08). Users report listings that look suspicious, inappropriate, duplicated or wrong. Moderators review reports and hide, restore or remove listings, or suspend accounts, and every action must be auditable. The listing lifecycle already has `hidden` and `removed` with moderator-only transitions (SRS 4.2), and ADR-012 added the audit trail.

## Decision

**Reports are rows; the queue is per listing.**
- A signed-in user can report a listing they can see that isn't their own, with a reason (suspicious, inappropriate, duplicate, incorrect, other) and optional details.
- One open report per reporter and listing, held by a partial unique index, and 20 reports an hour per user.
- The queue (`GET /moderation/reports`) shows each listing with open reports once, with all its open reports, the longest-waiting first. A moderator decides about the listing, not about each report.
- Reporters stay anonymous: the queue shows reasons and details, never who reported. The listing's owner is never told who reported them.

**Actions:**

| Action | Listing | Reports | Also |
|---|---|---|---|
| hide | active, claim_pending or resolved → hidden | close as actioned | the owner is notified |
| restore | hidden → the status it had before it was hidden | close as actioned | matched again if it is active |
| remove | hidden → removed (final) | close as actioned | open claims close; the owner and claimants are notified |
| dismiss | unchanged | close as dismissed | |
| suspend / reinstate | | | the account's sessions end and sign-in is refused; reinstating allows it again |

- **Restoring returns a listing to where it was.** A listing hidden mid-claim comes back as `claim_pending` with its accepted claim intact. One hidden after its return comes back `resolved`, not as a fresh active listing. The previous status comes from the listing's event history.
- **Removal goes through hiding first**, as the lifecycle already says, so nothing is removed in one click.
- A listing action is one transaction, like a claim change:
  - the listing moves only if it is still in the status the route saw, otherwise 409
  - its open reports close
  - the owner is notified (`listing_moderated`)
  - the audit event is written
- **Suspension** sets `users.status`. The account's sessions end at once, sign-in answers 403 "This account is suspended" (only after a correct password, so guessing doesn't reveal it), and a session that slips through is refused too.
  - The account's listings stay as they are, because the moderator decides about each one.
  - Moderators can suspend ordinary users only, never another moderator, an admin or themselves.

**Who sees what.**
- Moderators (`role = moderator`) can open hidden and removed listings and their photos, to judge them. They can't open drafts or listings their owner withdrew, which were never public.
- Everything under `/moderation` answers 404 to anyone else, as if it weren't there.
- Admins don't moderate, in line with SRS 2.3: they manage settings, not content.

**Audit.**
- Every moderation action is recorded with the moderator, the target and details: from and to status, how many reports closed, and the moderator's note.
- Recorded actions: `listing.hide`, `listing.restore`, `listing.remove`, `report.dismiss`, `user.suspend`, `user.reinstate`.
- `GET /moderation/audit` lists the trail newest first, optionally for one listing, claim or user. It includes the claim events of ADR-012. A deleted moderator shows as "deleted user".

## Alternatives considered

- **A queue of reports rather than listings.** Three reports about one listing would mean three decisions about the same thing.
- **Restore always to active.** Simpler, but it would put a listing with an accepted claim back on the market, or reopen one whose item was already returned.
- **Suspension hides the account's listings.** It is often right, but not always: a user may be suspended for a claim message while their listings are genuine. The moderator hides what needs hiding.
- **Telling the owner who reported them.** It invites retaliation. The owner learns only that a moderator acted.

## Consequences

- There is no screen for giving someone the moderator role yet. Until admin settings exist, an operator sets it in the database (runbook, Moderation).
- Moderator access to hidden listings costs one extra user lookup, but only when the plain visibility rule says no, so public pages don't pay for it.
