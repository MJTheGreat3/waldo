"""The matching job against a real, migrated Postgres with pgvector.

Needs DATABASE_URL for a database the api's migrations have run on
(`make test-integration` uses compose's). The matcher and photo storage are
fakes, so each test chooses the vectors. Every row a test makes belongs to
users it creates, and deleting them at the end cascades to the rest.
"""

import math
import os
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.matching import Deps, MatcherUnavailable, match_listing
from app.scoring import Config

pytestmark = pytest.mark.integration

T0 = datetime.now(UTC) - timedelta(days=3)
DIM = 8


def unit(*values) -> list[float]:
    v = list(values) + [0.0] * (DIM - len(values))
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


UMBRELLA = unit(1, 0)
UMBRELLA_AGAIN = unit(1, 0.25)  # cosine 0.97 with UMBRELLA
SOMETHING_ELSE = unit(0, 1)


class FakeMatcher:
    def __init__(self, vectors: dict[bytes, list[float]], version="test-1"):
        self.vectors, self.version, self.calls, self.down = vectors, version, 0, False

    def model_version(self):
        if self.down:
            raise MatcherUnavailable("down")
        return self.version

    def embed(self, jpeg):
        self.calls += 1
        return self.version, self.vectors[jpeg]


class FakeStore:
    def full(self, photo_id):
        return str(photo_id).encode()


@pytest.fixture
def db():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    users = []

    class World:
        vectors: dict[bytes, list[float]] = {}
        matcher = FakeMatcher(vectors)
        deps = Deps(
            connect=lambda: psycopg.connect(url),
            matcher=matcher,
            store=FakeStore(),
            config=Config(),
        )

        def user(self):
            uid = uuid.uuid4()
            with psycopg.connect(url) as conn:
                conn.execute(
                    "INSERT INTO users (id, email, display_name, password_hash)"
                    " VALUES (%s, %s, 'Test', 'x')",
                    (uid, f"match-{uid}@example.com"),
                )
            users.append(uid)
            return uid

        def listing(self, owner, kind, vectors, status="active", category="accessories",
                    area="Library 2nd floor", start=T0, hours=2):
            lid = uuid.uuid4()
            with psycopg.connect(url) as conn:
                conn.execute(
                    "INSERT INTO listings (id, owner_id, kind, title, description, category,"
                    " area, occurred_from, occurred_to, status)"
                    " VALUES (%s, %s, %s, 'Blue umbrella', 'Folding, wooden handle.', %s, %s,"
                    " %s, %s, %s)",
                    (lid, owner, kind, category, area, start, start + timedelta(hours=hours),
                     status),
                )
            for vector in vectors:
                self.photo(lid, vector)
            return lid

        def photo(self, listing_id, vector):
            pid = uuid.uuid4()
            with psycopg.connect(url) as conn:
                conn.execute(
                    "INSERT INTO listing_photos (id, listing_id, width, height, size_bytes)"
                    " VALUES (%s, %s, 800, 600, 1000)",
                    (pid, listing_id),
                )
            self.vectors[str(pid).encode()] = vector
            return pid

        def sql(self, query, *params):
            with psycopg.connect(url) as conn:
                return conn.execute(query, params).fetchall()

        def matches(self, listing_id):
            return self.sql(
                "SELECT lost_listing_id, found_listing_id, band, visual_score, model_version"
                " FROM matches WHERE lost_listing_id = %s OR found_listing_id = %s"
                " ORDER BY score DESC",
                listing_id,
                listing_id,
            )

        def run(self, listing_id):
            return match_listing(str(listing_id), self.deps)

    yield World()
    with psycopg.connect(url) as conn:
        conn.execute("DELETE FROM users WHERE id = ANY(%s)", (users,))


def test_finds_the_same_item_and_nothing_else(db):
    alice, bob, carol = db.user(), db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [SOMETHING_ELSE, UMBRELLA_AGAIN])
    unrelated = db.listing(carol, "found", [SOMETHING_ELSE])
    # Not candidates: another lost one, a draft, the owner's own, and one found long after.
    db.listing(bob, "lost", [UMBRELLA])
    db.listing(bob, "found", [UMBRELLA], status="draft")
    db.listing(alice, "found", [UMBRELLA])
    db.listing(carol, "found", [UMBRELLA], start=T0 + timedelta(days=90))
    for listing in (found, unrelated):
        db.run(listing)

    result = db.run(lost)

    assert result["matches"] == 1
    assert result["high"] == 1
    [(lost_id, found_id, band, visual, model)] = db.matches(lost)
    assert (lost_id, found_id, band, model) == (lost, found, "high", "test-1")
    # The best pair of photos counts, not the average.
    assert visual == pytest.approx(0.97, abs=0.01)
    assert db.matches(unrelated) == []


def notifications(db, *users):
    return db.sql(
        "SELECT user_id, listing_id, kind FROM notifications WHERE user_id = ANY(%s)"
        " ORDER BY created_at",
        list(users),
    )


def test_both_owners_are_notified_once_about_a_strong_match(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    assert db.run(lost)["notified"] == 2
    assert sorted(notifications(db, alice, bob)) == sorted(
        [(alice, lost, "strong_match"), (bob, found, "strong_match")]
    )
    # Running either side again, or a retry, adds nothing.
    assert db.run(lost)["notified"] == 0
    assert db.run(found)["notified"] == 0
    assert len(notifications(db, alice, bob)) == 2


def test_a_weaker_match_notifies_nobody_until_it_is_strong(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN], category="keys", area="Gym")
    db.run(found)
    db.run(lost)
    [(_, _, band, _, _)] = db.matches(lost)
    assert band == "medium"
    assert notifications(db, alice, bob) == []
    db.sql("UPDATE listings SET category = 'accessories', area = 'Library' WHERE id = %s"
           " RETURNING id", found)
    assert db.run(found)["notified"] == 2


def test_the_pair_is_found_from_either_side(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    db.run(lost)  # nothing found yet
    assert db.matches(lost) == []
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    assert [(m[0], m[1]) for m in db.matches(found)] == [(lost, found)]


def test_running_again_changes_nothing(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    db.run(lost)
    calls = db.matcher.calls
    db.run(lost)
    db.run(found)
    assert len(db.matches(lost)) == 1
    # Embeddings are reused.
    assert db.matcher.calls == calls


def test_a_changed_photo_removes_the_match(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    db.run(lost)
    db.sql("DELETE FROM listing_photos WHERE listing_id = %s RETURNING id", found)
    db.photo(found, SOMETHING_ELSE)
    result = db.run(found)
    assert result["removed"] == 1
    assert db.matches(lost) == []


def test_a_match_with_feedback_is_kept_when_it_no_longer_qualifies(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    db.run(lost)
    [(match_id,)] = db.sql("SELECT id FROM matches WHERE lost_listing_id = %s", lost)
    db.sql(
        "INSERT INTO match_feedback (match_id, user_id, verdict) VALUES (%s, %s, 'confirmed')"
        " RETURNING match_id",
        match_id,
        alice,
    )
    db.sql("DELETE FROM listing_photos WHERE listing_id = %s RETURNING id", found)
    db.photo(found, SOMETHING_ELSE)
    assert db.run(found)["removed"] == 0
    assert len(db.matches(lost)) == 1


def test_a_changed_category_lowers_the_band(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    db.run(lost)
    db.sql("UPDATE listings SET category = 'keys', area = 'Gym' WHERE id = %s RETURNING id", found)
    db.run(found)
    [(_, _, band, _, _)] = db.matches(lost)
    assert band == "medium"


def test_listings_that_are_not_active_are_skipped(db):
    alice = db.user()
    draft = db.listing(alice, "lost", [UMBRELLA], status="draft")
    assert db.run(draft)["skipped"] == "draft"
    assert db.run(uuid.uuid4())["skipped"] == "deleted"
    assert db.matcher.calls == 0


def test_a_new_model_embeds_again_and_relabels_the_match(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    db.run(lost)
    db.matcher.version = "test-2"
    db.run(found)
    db.run(lost)
    [(_, _, _, _, model)] = db.matches(lost)
    assert model == "test-2"
    versions = db.sql(
        "SELECT DISTINCT model_version FROM photo_embeddings e JOIN listing_photos p"
        " ON p.id = e.photo_id WHERE p.listing_id = %s ORDER BY 1",
        lost,
    )
    assert versions == [("test-1",), ("test-2",)]


def test_the_canary_is_shadowed_and_cannot_fail_the_job(db):
    from app.canary import Shadow

    class BrokenCanary:
        calls = 0

        def embed(self, jpeg):
            BrokenCanary.calls += 1
            raise MatcherUnavailable("canary down")

    db.deps.shadow = Shadow(BrokenCanary(), share=1)
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)
    assert db.run(lost)["matches"] == 1
    # Each photo went to the canary once, and nothing it returned was stored.
    assert BrokenCanary.calls == 2
    assert db.sql("SELECT count(*) FROM photo_embeddings WHERE model_version <> 'test-1'"
                  " AND photo_id IN (SELECT id FROM listing_photos WHERE listing_id IN (%s, %s))",
                  lost, found) == [(0,)]


def test_a_down_matcher_fails_the_job_so_it_is_retried(db):
    alice = db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    db.matcher.down = True
    with pytest.raises(MatcherUnavailable):
        db.run(lost)


def test_an_admins_thresholds_apply_from_the_next_job(db):
    alice, bob = db.user(), db.user()
    lost = db.listing(alice, "lost", [UMBRELLA])
    found = db.listing(bob, "found", [UMBRELLA_AGAIN])
    db.run(found)  # embeds the found photo, so the lost listing has a candidate
    db.run(lost)
    [(_, _, band, _, _)] = db.matches(lost)
    assert band == "high"
    db.sql("INSERT INTO app_settings (key, value) VALUES ('match_high', '0.99'::jsonb)"
           " RETURNING key")
    try:
        db.run(lost)
        [(_, _, band, _, _)] = db.matches(lost)
        assert band == "medium"
    finally:
        db.sql("DELETE FROM app_settings WHERE key = 'match_high' RETURNING key")
