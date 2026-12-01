# ADR-014: Admin settings as database overrides, read where they are used

- Status: accepted
- Date: 2026-12-01

## Context

FR-026 (a Should) asks for administrators to configure match thresholds, upload limits and selected system settings. The thresholds live in the worker's environment (ADR-007) and the upload limits in the api's. Changing either today means a Helm values change and a rollout. Admins also need a way to make someone a moderator: ADR-013 left that to a SQL statement.

## Decision

**Overrides in a table, defaults where they are now.**
- `app_settings` holds one row per key an admin changed, with who changed it and when. A key with no row keeps its default: the worker's `MATCH_*` environment value, or the api's setting. An empty table changes nothing.
- The catalogue of keys, their labels, bounds and defaults is in the api (`app/admin/catalog.py`):

| Key | Bounds | Default | Read by |
|---|---|---|---|
| `match_high`, `match_medium`, `match_low` | 0 to 1, high > medium > low | 0.75, 0.6, 0.45 | the worker, at the start of every match job |
| `match_min_visual` | 0 to 1 | 0.5 | the worker |
| `max_photos_per_listing` | 1 to 10 | 5 | the api, at every upload |
| `max_photo_mb` | 1 to 10 (nginx caps requests at 10 MB) | 5 | the api |

- **Read where used, no cache.** One small query per match job and per upload, so a change applies from the next job or upload, with no restart and no cache to invalidate.
- **A bad row cannot stop matching.** The api validates every change. The worker also ignores an override that would leave the bands out of order and keeps its own values.
- **Existing matches keep their band** until their listing is matched again (an edit, a new photo, or a new candidate). Re-scoring everything on a threshold change would be a batch job, out of scope.
- The weights are not in the catalogue. Changing them needs the evaluation run again (ADR-007), which an admin page can't do.

**Roles.**
- An admin finds an account by exact email and makes it a moderator, or back to a user.
- Admins can't change their own role or another admin's, and can't make admins. That stays a database operation, so the screen can't create someone with full control. The first admin is also made in the database (runbook).
- Roles are read on every request, so a change applies at once, with no new sign-in.

**Audit.**
- `settings.update` records each key's from and to values.
- `user.role` records from and to.
- Both use the same `audit_events` table as claims and moderation.

**Access.** Everything under `/admin` is for `role = admin` only. Anyone else gets 404, moderators included.

## Alternatives considered

- **Helm values only.** They are already there, but each change is a deploy, and FR-026 asks for admins, not operators.
- **A cached config with a reload signal.** It saves a query per job, but adds invalidation across api pods and worker processes for values that change a few times in the project's life.
- **Listing all accounts for role management.** Convenient, but it shows every email address to every admin. Exact lookup is enough to hand out a role.

## Consequences

- Two places define the match defaults: the worker's `scoring.py` and the api's catalogue. They are the same numbers, and the catalogue says where they come from.
- The api and the worker both depend on the `app_settings` table, so the migration has to run before either reads it. Migrations run in the api pod's `migrate` init container, not before the rollout as a whole, so in the deploy that adds the table a new worker pod can start a match job before the new api pod has migrated. That job fails on the missing table, and its retries (10 s, 60 s, 300 s, ADR-007) run it again once the table exists. The api's own reads wait for its init container, so they are never early.
