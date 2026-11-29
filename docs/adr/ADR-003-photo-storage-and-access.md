# ADR-003: Photos are re-encoded by the api, kept in a private bucket and served through the api

- Status: accepted
- Date: 2026-11-29

## Context

Every listing needs at least one photo (FR-005). The SRS asks for uploads that are validated for type, size, dimensions and content (FR-006), not trusted, and protected against scripts, oversized files, decompression bombs and malformed images. It also asks for configurable limits (initially JPEG, PNG or WebP, at most 5 photos of 5 MB each), image bytes kept outside Postgres, rate limits on uploads (NFR-019), and access "through controlled URLs or API".

Photos also carry risk for the people in them. A phone photo's EXIF usually holds the GPS position where it was taken, often the owner's home, plus the camera's serial number. A draft listing, or one that was withdrawn, must not leak its photos.

SeaweedFS is the object store (ADR-001). It speaks S3 and refuses anonymous access.

## Decision

**Upload through the api, never straight to the bucket.** The browser posts `multipart/form-data` to `POST /listings/{id}/photos`, one photo per request. The api checks, cheapest first:

1. The caller owns the listing, and the listing is still a draft or active. Otherwise it returns 404 or 409.
2. The listing has fewer than `max_photos_per_listing` photos (409).
3. The per-user rate limit, `photo_uploads_per_hour` (429 with `Retry-After`). Refused uploads count too, so retrying junk is not free.
4. Size. It reads at most `max_photo_bytes` + 1 bytes (413). nginx already refuses bodies over 10 MB.
5. Content. Pillow opens the file with only its JPEG, PNG and WebP decoders, so the bytes decide the type and the file name and `Content-Type` are ignored. Anything else is 415. Dimensions come from the header before any pixels are decoded: under 100 px on a side, over 12,000 px on a side, or over 40 megapixels is 422. That is what stops a decompression bomb, such as a 6 KB PNG that claims 49 megapixels. Pillow's own bomb check is set to the same limit as a backstop. Then every pixel is decoded, so truncated and corrupt files fail here (422). Decoding runs on a worker thread.

**Store a fresh JPEG, not the upload.** The decoded image is rotated upright using its EXIF orientation. Its pixels are then copied into a new RGB image, with transparency turned white, and written out as a progressive JPEG at quality 85 in two sizes: full at 1600 px on the long edge and a thumbnail at 400 px. Small photos are never scaled up. Nothing from the original survives: no EXIF (so no GPS or serial), no ICC profile, no comments, and no extra bytes appended after the image. Polyglot files and parser exploits never reach storage or another browser.

**Keys come from random ids.** A photo gets a UUID, and its objects are `photos/{id}/full.jpg` and `photos/{id}/thumb.jpg`. User input never forms part of a key, so path tricks have nothing to work with. The objects are written first and the `listing_photos` row (id, listing, width, height, size) second. If storage fails, the api returns 503 and no row is written. If the row fails, the objects are deleted again.

**The count limit holds under concurrency.** Inserting a row locks the listing row (`SELECT … FOR UPDATE`) and counts again. Two uploads racing for the last slot can't both succeed. An integration test races two of them against Postgres.

**Serve through the api.** `GET /photos/{id}` and `GET /photos/{id}/thumb` apply the same visibility rule as the listing:
- **Visible:** an active, claim-pending or resolved listing is visible to everyone; anything else only to its owner.
- **Not visible:** the request gets a 404, never a 403, so a photo id reveals nothing.

Responses are `image/jpeg` with `nosniff`, `Content-Disposition: inline` and `Cache-Control: private, max-age=3600`. They are private because visibility changes when a listing is withdrawn, so shared caches must not keep a copy. The bucket stays private, and its credentials live only in the api's Secret.

**Lifecycle rules.**
- A listing needs at least one photo to be published.
- An active listing can't lose its last photo.
- Photos are frozen once a listing leaves draft and active (claim pending, resolved, closed).
- Deleting a photo removes the row first and the objects second (best effort). A leftover object costs disk space but is unreachable, because nothing points at its id.
- Deleting a listing cascades to its photo rows. The objects for deleted accounts are cleaned up with account deletion (FR-003).

## Alternatives considered

- **Presigned uploads straight to SeaweedFS** (ADR-001 mentioned these). They save the api from handling the bytes, but the upload would land in the bucket as sent, EXIF and all. It would then need a second pass to validate and re-encode it, and a quarantine area until that pass finished. At 5 MB and a handful of photos per listing, the api handles the bytes easily.
- **Presigned or public download URLs.** These are cheaper to serve, but they would keep working after a listing is withdrawn, until they expired or for ever. Checking visibility on every request costs one indexed lookup.
- **Keeping the original next to the re-encoded copy.** The original would be useful to the matcher later, but it carries exactly the metadata we want gone. If the matcher needs more detail, the full size can be raised instead.
- **Stripping EXIF without re-encoding.** This removes the GPS but leaves the original bytes, so the parser risks and polyglots remain. Re-encoding also makes every photo the same format, which simplifies the matcher.
- **Photos in Postgres (`bytea`).** The SRS rules this out, and it would bloat backups and the WAL.

## Consequences

- Every photo request goes through the api: one row lookup, one listing lookup and one object read. A CDN, or nginx caching keyed on visibility, could take this over if load ever needs it.
- Upload latency includes decoding and two JPEG encodes, about 100 ms for a phone photo on the server Mac.
- The limits live in `Settings` (`max_photos_per_listing`, `max_photo_bytes`, `photo_uploads_per_hour`), so the admin settings of FR-026 can change them later. The pixel limits are constants in `app/photos/images.py`.
- The SRS proposes `/listings/{id}/images`. The api uses `photos`, because "image" already means container images everywhere else in this project.
- The S3 store's own tests run against SeaweedFS in `make test-integration`. The CI integration stage has no SeaweedFS yet, so they skip there. The rest of the photo code is covered by unit tests with an in-memory store.
