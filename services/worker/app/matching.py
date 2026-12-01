"""The matching job: embed a listing's photos, rank the other kind, store the matches.

Safe to run any number of times for the same listing (NFR-006): embeddings are
keyed by photo and model version, matches by the (lost, found) pair, and both
are written with upserts. The api owns the schema (migration 0006).
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from functools import lru_cache

import boto3
import psycopg
from botocore.config import Config as BotoConfig

from app.canary import SECONDS, Shadow
from app.scoring import Config, Side, score

log = logging.getLogger("waldo.worker.matching")


class MatcherUnavailable(RuntimeError):
    """The matcher is down or not ready; RQ retries the job later."""


# Outside dependencies, replaceable in tests.


class Matcher:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def _call(self, request, timeout):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MatcherUnavailable(f"matcher: {exc}") from exc

    def model_version(self) -> str:
        return self._call(f"{self.url}/model-info", timeout=5)["version"]

    def embed(self, jpeg: bytes) -> tuple[str, list[float]]:
        request = urllib.request.Request(
            f"{self.url}/embed", data=jpeg, headers={"Content-Type": "image/jpeg"}, method="POST"
        )
        body = self._call(request, timeout=30)
        return body["model_version"], body["embedding"]


class PhotoStore:
    def __init__(self):
        self.bucket = os.environ["S3_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=os.environ["S3_ENDPOINT"],
            aws_access_key_id=os.environ["S3_ACCESS_KEY"],
            aws_secret_access_key=os.environ["S3_SECRET_KEY"],
            region_name="us-east-1",
            config=BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2, "mode": "standard"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def full(self, photo_id: uuid.UUID) -> bytes:
        # Same key as the api's app.photos.storage.full_key.
        key = f"photos/{photo_id}/full.jpg"
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()


@dataclass
class Deps:
    connect: object  # () -> psycopg.Connection
    matcher: Matcher
    store: PhotoStore
    config: Config
    # A canary matcher that gets a share of the embeds as shadow calls (ADR-011), or None.
    shadow: Shadow | None = None


@lru_cache
def default_deps() -> Deps:
    url = os.environ["DATABASE_URL"]
    return Deps(
        connect=lambda: psycopg.connect(url, autocommit=False, connect_timeout=5),
        matcher=Matcher(os.getenv("MATCHER_URL", "http://localhost:8001")),
        store=PhotoStore(),
        config=Config.from_env(),
        shadow=(
            Shadow(Matcher(os.environ["MATCHER_CANARY_URL"]),
                   float(os.getenv("MATCHER_CANARY_SHARE", "0.25")))
            if os.getenv("MATCHER_CANARY_URL") else None
        ),
    )


# The job.

LISTING = """
SELECT id, owner_id, kind, status, category, area, occurred_from, occurred_to
FROM listings WHERE id = %s
"""

MISSING_EMBEDDINGS = """
SELECT p.id FROM listing_photos p
WHERE p.listing_id = %s
  AND NOT EXISTS (
    SELECT 1 FROM photo_embeddings e WHERE e.photo_id = p.id AND e.model_version = %s
  )
"""

# Active listings of the other kind, from someone else, in the date window, with
# their best photo-to-photo similarity to this listing. `lo`/`hi` bound the
# other listing's dates; see _window.
CANDIDATES = """
WITH mine AS (
  SELECT e.embedding FROM photo_embeddings e
  JOIN listing_photos p ON p.id = e.photo_id
  WHERE p.listing_id = %(id)s AND e.model_version = %(model)s
)
SELECT l.id, l.category, l.area, l.occurred_from, l.occurred_to,
       max(1 - (e.embedding <=> m.embedding)) AS visual
FROM listings l
JOIN listing_photos p ON p.listing_id = l.id
JOIN photo_embeddings e ON e.photo_id = p.id AND e.model_version = %(model)s
CROSS JOIN mine m
WHERE l.status = 'active' AND l.kind = %(other)s AND l.owner_id <> %(owner)s
  AND l.occurred_to >= %(to_after)s AND l.occurred_from <= %(from_before)s
GROUP BY l.id
ORDER BY visual DESC
LIMIT %(limit)s
"""

UPSERT = """
INSERT INTO matches (lost_listing_id, found_listing_id, visual_score, category_score,
                     area_score, time_score, score, band, model_version)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (lost_listing_id, found_listing_id) DO UPDATE SET
  visual_score = EXCLUDED.visual_score, category_score = EXCLUDED.category_score,
  area_score = EXCLUDED.area_score, time_score = EXCLUDED.time_score,
  score = EXCLUDED.score, band = EXCLUDED.band, model_version = EXCLUDED.model_version,
  updated_at = now()
RETURNING id
"""

# Both owners hear about a match the first time it is high (FR-017). The unique key
# (user, kind, match) makes a rerun, a retry or a later rescore a no-op.
NOTIFY = """
INSERT INTO notifications (user_id, kind, listing_id, match_id)
SELECT owner_id, 'strong_match', id, %(match)s FROM listings WHERE id IN (%(lost)s, %(found)s)
ON CONFLICT (user_id, kind, match_id) DO NOTHING
"""

# Pairs with this listing whose other side is not in the list just kept. A pair
# an owner gave feedback on stays: the verdicts are the labels for tuning (ADR-007).
_KEEP = "NOT EXISTS (SELECT 1 FROM match_feedback f WHERE f.match_id = matches.id)"
STALE = {
    "lost": "DELETE FROM matches WHERE lost_listing_id = %s"
    " AND NOT (found_listing_id = ANY(%s)) AND " + _KEEP,
    "found": "DELETE FROM matches WHERE found_listing_id = %s"
    " AND NOT (lost_listing_id = ANY(%s)) AND " + _KEEP,
}


def _side(row) -> Side:
    return Side(category=row[0], area=row[1], occurred_from=row[2], occurred_to=row[3])


def _window(kind: str, me: Side, config: Config) -> dict:
    """The other listing's date bounds. A found item must turn up after the loss
    (less `slack`) and within `window` of it."""
    if kind == "lost":
        # Other is found: found.to >= lost.from - slack, found.from <= lost.to + window.
        return {
            "to_after": me.occurred_from - config.slack,
            "from_before": me.occurred_to + config.window,
        }
    # Other is lost: found.to >= lost.from - slack  =>  lost.from <= found.to + slack;
    # found.from <= lost.to + window  =>  lost.to >= found.from - window.
    return {
        "to_after": me.occurred_from - config.window,
        "from_before": me.occurred_to + config.slack,
    }


def _embed_missing(conn, deps: Deps, listing_id, model: str) -> int:
    missing = [row[0] for row in conn.execute(MISSING_EMBEDDINGS, (listing_id, model))]
    for photo_id in missing:
        jpeg = deps.store.full(photo_id)
        started = time.perf_counter()
        version, vector = deps.matcher.embed(jpeg)
        SECONDS.labels("stable").observe(time.perf_counter() - started)
        if deps.shadow:
            deps.shadow.compare(jpeg, vector)
        if version != model:
            # The matcher was replaced mid-job; the retry starts again on the new model.
            raise MatcherUnavailable(f"model changed from {model} to {version}")
        conn.execute(
            "INSERT INTO photo_embeddings (photo_id, model_version, embedding)"
            " VALUES (%s, %s, %s::vector) ON CONFLICT DO NOTHING",
            (photo_id, model, json.dumps(vector)),
        )
    conn.commit()
    return len(missing)


SETTINGS = "SELECT key, value FROM app_settings WHERE key LIKE 'match\\_%'"


def match_listing(listing_id: str, deps: Deps | None = None) -> dict:
    deps = deps or default_deps()
    listing_id = uuid.UUID(listing_id)
    with deps.connect() as conn:
        # An admin's thresholds (FR-026, ADR-014) apply from the next job, no restart.
        config = deps.config.with_overrides(dict(conn.execute(SETTINGS).fetchall()))
        row = conn.execute(LISTING, (listing_id,)).fetchone()
        if row is None:
            return {"listing": str(listing_id), "skipped": "deleted"}
        _, owner, kind, status, *rest = row
        if status != "active":
            # Its matches stay, but only matches between active listings are shown.
            return {"listing": str(listing_id), "skipped": status}
        me = _side(rest)

        model = deps.matcher.model_version()
        embedded = _embed_missing(conn, deps, listing_id, model)

        other = "found" if kind == "lost" else "lost"
        params = {
            "id": listing_id,
            "model": model,
            "other": other,
            "owner": owner,
            "limit": config.max_candidates,
            **_window(kind, me, config),
        }
        kept = {}
        for cand_id, *cand, visual in conn.execute(CANDIDATES, params):
            them = _side(cand)
            lost, found = (me, them) if kind == "lost" else (them, me)
            s = score(float(visual), lost, found, config)
            if s.band:
                kept[cand_id] = s
        best = sorted(kept.items(), key=lambda item: item[1].score, reverse=True)
        best = best[: config.max_matches]

        notified = 0
        for cand_id, s in best:
            lost_id, found_id = (listing_id, cand_id) if kind == "lost" else (cand_id, listing_id)
            (match_id,) = conn.execute(
                UPSERT,
                (lost_id, found_id, s.visual, s.category, s.area, s.time, s.score, s.band, model),
            ).fetchone()
            if s.band == "high":
                notified += conn.execute(
                    NOTIFY, {"match": match_id, "lost": lost_id, "found": found_id}
                ).rowcount
        # Pairs with this listing that no longer qualify: its photos, dates, area or
        # category changed, or the model did.
        removed = conn.execute(
            STALE[kind], (listing_id, [cand_id for cand_id, _ in best])
        ).rowcount
        conn.commit()

    result = {
        "listing": str(listing_id),
        "model": model,
        "embedded": embedded,
        "matches": len(best),
        "removed": removed,
        "high": sum(1 for _, s in best if s.band == "high"),
        "notified": notified,
    }
    log.info("listing matched", extra=result)
    return result
