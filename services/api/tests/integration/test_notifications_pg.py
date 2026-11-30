"""The notification repository against the real schema."""

import anyio
import psycopg
import pytest

from app.notifications.repository import SqlNotificationRepository

pytestmark = pytest.mark.integration


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


@pytest.fixture
def world(db):
    w = type("World", (), {})()
    w.alice = one(db, "INSERT INTO users (id, email, display_name, password_hash)"
                  " VALUES (gen_random_uuid(), 'a@example.com', 'A', 'h') RETURNING id")
    w.bob = one(db, "INSERT INTO users (id, email, display_name, password_hash)"
                " VALUES (gen_random_uuid(), 'b@example.com', 'B', 'h') RETURNING id")
    w.listing = one(
        db,
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status) VALUES (gen_random_uuid(), %s, 'lost',"
        " 'Blue umbrella', 'Folding, wooden handle.', 'accessories', 'Library', now(), now(),"
        " 'active') RETURNING id",
        w.alice,
    )
    w.notes = [
        one(db, "INSERT INTO notifications (user_id, kind, listing_id, created_at)"
            " VALUES (%s, 'strong_match', %s, now() - make_interval(mins => %s)) RETURNING id",
            w.alice, w.listing, minutes)
        for minutes in (30, 1)
    ]
    return w


def run(make_session, method, *args):
    async def go():
        async with make_session() as session:
            return await getattr(SqlNotificationRepository(session), method)(*args)

    return anyio.run(go)


def test_latest_newest_first_with_the_listing(make_session, world):
    rows = run(make_session, "latest", world.alice)
    assert [n.id for n, _ in rows] == [world.notes[1], world.notes[0]]
    assert rows[0][1].title == "Blue umbrella"
    assert run(make_session, "unread", world.alice) == 2
    assert run(make_session, "latest", world.bob) == []


def test_mark_read_only_touches_the_users_own_unread(make_session, world):
    assert run(make_session, "mark_read", world.bob, None) == 0
    assert run(make_session, "mark_read", world.alice, [world.notes[0]]) == 1
    assert run(make_session, "mark_read", world.alice, [world.notes[0]]) == 0
    assert run(make_session, "unread", world.alice) == 1
    assert run(make_session, "mark_read", world.alice, None) == 1
    assert run(make_session, "unread", world.alice) == 0


def test_once_per_user_and_match_and_only_known_kinds(db, world):
    match = one(
        db,
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status) VALUES (gen_random_uuid(), %s, 'found',"
        " 'Umbrella', 'Found by the library.', 'accessories', 'Library', now(), now(),"
        " 'active') RETURNING id",
        world.bob,
    )
    match = one(
        db,
        "INSERT INTO matches (lost_listing_id, found_listing_id, visual_score, category_score,"
        " area_score, time_score, score, band, model_version)"
        " VALUES (%s, %s, 1, 1, 1, 1, 0.9, 'high', 'x') RETURNING id",
        world.listing, match,
    )
    insert = ("INSERT INTO notifications (user_id, kind, listing_id, match_id)"
              " VALUES (%s, %s, %s, %s)")
    db.execute(insert, (world.alice, "strong_match", world.listing, match))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(insert, (world.alice, "strong_match", world.listing, match))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(insert, (world.alice, "something", world.listing, None))


def test_deleting_the_listing_removes_its_notifications(make_session, db, world):
    db.execute("DELETE FROM listings WHERE id = %s", (world.listing,))
    assert run(make_session, "latest", world.alice) == []
    assert run(make_session, "unread", world.alice) == 0
