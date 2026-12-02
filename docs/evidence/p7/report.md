# P7 evidence: backup and restore, and the database-down 503, 2026-12-02

Both run on the server Mac against the kind cluster, on main b53afcf0, after the rebuild ([rebuild.md](rebuild.md)) and with no deploy running. The raw results are in `backup/` and `database/`.

## Backup and restore: `tests/backup/test.sh` (`backup/`)

Passes, 9 of 9 checks. Run at 05:43:50 UTC, 30 seconds end to end.

- The test made a throwaway account with one listing and one photo, then backed up: 3 s for 145 KB of database and 2.7 MB of photos.
- It deleted the account and the listing: the listing answered 404 and the account could not sign in.
- The restore took 24 s. The listing came back, the account signed in with its old password, the photo was byte for byte the same (sha256), and the migration version, the row counts and the object count matched the backup.
- Afterwards no `backup-test-*` account was left, Browse showed the 47 listings it had before, and the backup the test keeps (`reports/backup/data`) was deleted, since it held the whole database.

This repeats the run in #100 (2026-12-01, also 9 of 9, a 3 s backup and a 24 s restore) on a larger database, and covers SRS 6.4: "a backup and restore test should be performed before final demo".

## Database down: `tests/failure/inject.sh database` (`database/`)

Passes, 5 of 5 checks. Run at 05:44:25 UTC, 26 seconds end to end.

- With Postgres scaled to 0, the api's readiness failed, so it left the Service.
- A request got a controlled **503** with `Retry-After` and the body `{"detail":"The service is unavailable. Try again shortly."}`. In the P6 run it was a 504 after nginx's 60 second timeout ([evidence/p6](../p6/report.md), failure injection); #95 made the frontend's nginx answer 503 itself after 5 seconds.
- With Postgres back, the api answered again with no manual step, and the test account was still there.

So all six SRS section 11 scenarios now behave as the SRS says on the server.

After both runs, the scaled objects were still owned only by Helm (no `kubectl` field manager), so the next `helm upgrade` is not blocked.
