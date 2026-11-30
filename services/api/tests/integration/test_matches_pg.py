"""The match repository against the real schema: who sees what, and feedback upserts."""

import uuid
from datetime import UTC, datetime, timedelta

import anyio
import psycopg
import pytest

from app.matches.repository import SqlMatchRepository

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


def user(conn, name):
    return conn.execute(
        "INSERT INTO users (id, email, display_name, password_hash)"
        " VALUES (gen_random_uuid(), %s, %s, 'h') RETURNING id",
        (f"{name}@example.com", name),
    ).fetchone()[0]


def listing(conn, owner, kind, title, status="active"):
    return conn.execute(
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status, published_at)"
        " VALUES (gen_random_uuid(), %s, %s, %s, 'Folding, wooden handle.', 'accessories',"
        " 'Library', %s, %s, %s, now()) RETURNING id",
        (owner, kind, title, NOW - timedelta(days=2), NOW - timedelta(days=1), status),
    ).fetchone()[0]


def match(conn, lost, found, score=0.8, band="high"):
    return conn.execute(
        "INSERT INTO matches (lost_listing_id, found_listing_id, visual_score, category_score,"
        " area_score, time_score, score, band, model_version)"
        " VALUES (%s, %s, 0.9, 1, 1, 1, %s, %s, '1.0.0') RETURNING id",
        (lost, found, score, band),
    ).fetchone()[0]


@pytest.fixture
def world(db):
    w = type("World", (), {})()
    w.alice, w.bob, w.carol = user(db, "alice"), user(db, "bob"), user(db, "carol")
    w.lost = listing(db, w.alice, "lost", "Blue umbrella")
    w.found = listing(db, w.bob, "found", "Umbrella by the library")
    w.match = match(db, w.lost, w.found)
    return w


def run(make_session, method, *args):
    async def go():
        async with make_session() as session:
            return await getattr(SqlMatchRepository(session), method)(*args)

    return anyio.run(go)


def test_each_owner_sees_it_from_their_side(make_session, world):
    [mine] = run(make_session, "for_owner", world.alice)
    assert (mine.match.id, mine.mine.id, mine.other.id) == (world.match, world.lost, world.found)
    [theirs] = run(make_session, "for_owner", world.bob)
    assert (theirs.mine.id, theirs.other.id) == (world.found, world.lost)
    assert run(make_session, "for_owner", world.carol) == []
    assert run(make_session, "get_for_owner", world.match, world.carol) is None


def test_one_listing_and_best_first(make_session, db, world):
    weaker = listing(db, world.carol, "found", "Grey umbrella")
    second = match(db, world.lost, weaker, score=0.5, band="low")
    other_lost = listing(db, world.alice, "lost", "Red scarf")
    ids = [r.match.id for r in run(make_session, "for_owner", world.alice, world.lost)]
    assert ids == [world.match, second]
    assert run(make_session, "for_owner", world.alice, other_lost) == []
    # Bob's listing id does not let Alice see Bob's side.
    assert run(make_session, "for_owner", world.alice, world.found) == []


@pytest.mark.parametrize("status", ["draft", "closed", "hidden", "claim_pending"])
def test_only_active_pairs_are_shown(make_session, db, world, status):
    db.execute("UPDATE listings SET status = %s WHERE id = %s", (status, world.found))
    assert run(make_session, "for_owner", world.alice) == []
    assert run(make_session, "get_for_owner", world.match, world.alice) is None


def test_feedback_upserts_per_owner(make_session, db, world):
    run(make_session, "set_feedback", world.match, world.alice, "helpful")
    run(make_session, "set_feedback", world.match, world.alice, "confirmed")
    run(make_session, "set_feedback", world.match, world.bob, "not_helpful")
    assert run(make_session, "get_for_owner", world.match, world.alice).verdict == "confirmed"
    assert run(make_session, "get_for_owner", world.match, world.bob).verdict == "not_helpful"
    rows = db.execute("SELECT count(*) FROM match_feedback").fetchone()[0]
    assert rows == 2
    run(make_session, "clear_feedback", world.match, world.alice)
    assert run(make_session, "get_for_owner", world.match, world.alice).verdict is None


def test_the_database_refuses_other_verdicts(db, world):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(
            "INSERT INTO match_feedback (match_id, user_id, verdict) VALUES (%s, %s, 'maybe')",
            (world.match, world.alice),
        )


def test_deleting_an_account_removes_its_matches_and_feedback(make_session, db, world):
    run(make_session, "set_feedback", world.match, world.bob, "helpful")
    db.execute("DELETE FROM users WHERE id = %s", (world.alice,))
    assert db.execute("SELECT count(*) FROM matches").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM match_feedback").fetchone()[0] == 0
    assert run(make_session, "for_owner", world.bob) == []


def test_unknown_match(make_session, world):
    assert run(make_session, "get_for_owner", uuid.uuid4(), world.alice) is None
