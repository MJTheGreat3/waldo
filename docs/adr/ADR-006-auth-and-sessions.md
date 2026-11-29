# ADR-006: Cookie sessions in Redis, with CSRF tokens

- Status: accepted
- Date: 2026-11-29

## Context

Waldo has one browser client served from the same origin as the api (nginx forwards `/api/` to it). Users sign in with an email and password. The SRS asks for roles (visitor, user, moderator, admin), account deletion, rate limits and protection against CSRF.

## Decision

- **Passwords** are hashed with argon2id using argon2-cffi's defaults (RFC 9106). Hashes made with older parameters are upgraded at the next login. Passwords are 10 to 128 characters with no composition rules (NIST SP 800-63B). A login for an unknown email still runs one argon2 verification, so its timing matches a wrong password, and both get the same 401.
- **Sessions** are server-side, in Redis. The browser holds a random 256-bit token in a cookie named `waldo_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, and `Secure` unless `COOKIE_SECURE=false` (only the plain-HTTP compose and kind setups set that). Redis stores the token's SHA-256, never the token, with a seven-day expiry that is extended on use. Every login and registration issues a new token and deletes the old one.
- **CSRF**: each session has its own random CSRF token, returned by `POST /auth/login`, `POST /auth/register` and `GET /auth/me`. Every state-changing request with a session must send it in `X-CSRF-Token`; it is compared in constant time. Register and login take only JSON, which a cross-site HTML form cannot send, and `SameSite=Lax` keeps the cookie off cross-site POSTs.
- **Rate limits** use Redis counters in fixed windows: 5 logins per email and 20 per client in 15 minutes, 10 registrations per client per hour. Over the limit returns 429 with `Retry-After`. The client is the last address in `X-Forwarded-For`, the one our nginx appends.
- **Signing out everywhere**: Redis also keeps a set per user listing the keys of their sessions. Changing the password ends every other session and issues a fresh token for the browser that made the change. Deleting the account ends all of them. Both actions ask for the current password again, rate-limited per account like login, so a stolen session cannot change the password or delete the account without it.
- **Roles** are stored on the user (`user`, `moderator`, `admin`); a visitor is anyone without a session. New accounts are `user`.

## Alternatives considered

- **JWTs in localStorage or cookies.** Cannot be revoked before they expire without a server-side list, which brings back the session store. In localStorage they are readable by any injected script.
- **Signed cookies holding the session data** (no store). Same revocation problem; logout and account deletion would not end other sessions.
- **Sessions in Postgres.** Works, but adds a write on every request to the one database, while Redis already runs for the job queue and has expiry built in.
- **A third-party identity provider (OAuth).** Needs internet access and accounts with a provider for a local demo, and the SRS needs our own roles anyway.
- **Double-submit CSRF cookie** instead of a token in the session. Equivalent here, but keeping the token in the session means there is one cookie and nothing for a subdomain to overwrite.

## Consequences

- Logging out removes that session at once; a password change or account deletion removes every session of the user at once.
- Losing Redis signs everyone out; data is not lost.
- The per-email limit lets someone lock an account out of logging in for 15 minutes by guessing wrong on purpose. Acceptable for this project; a CAPTCHA or per-account backoff would be the next step.
- Registration says when an email is already taken (409), which reveals that the account exists. Keeping registration usable is worth that here; login does not reveal it.
- The frontend must read the CSRF token from the login, register or `/auth/me` response and send it with every POST, PUT, PATCH and DELETE.
