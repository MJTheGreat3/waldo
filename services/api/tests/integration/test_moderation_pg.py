"""The moderation repository against the real schema."""

import anyio
import psycopg
import pytest

from app.claims.repository import Conflict
from app.models import Listing, User
from app.moderation.repository import ListingAction, SqlModerationRepository

pytestmark = pytest.mark.integration


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def user(db, name, role="user"):
    return one(db, "INSERT INTO users (id, email, display_name, password_hash, role)"
               " VALUES (gen_random_uuid(), %s, %s, 'h', %s) RETURNING id",
               f"{name}@example.com", name.title(), role)


def listing(db, owner, title, status="active"):
    return one(
        db,
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status) VALUES (gen_random_uuid(), %s, 'found', %s,"
        " 'A thing found on campus.', 'other', 'Library', now(), now(), %s) RETURNING id",
        owner, title, status,
    )


@pytest.fixture
def world(db):
    w = type("World", (), {})()
    w.owner, w.alice, w.carol = user(db, "bob"), user(db, "alice"), user(db, "carol")
    w.mod = user(db, "mod", "moderator")
    w.first = listing(db, w.owner, "Phone")
    w.second = listing(db, w.owner, "Scarf")
    return w


def call(make_session, fn):
    async def go():
        async with make_session() as session:
            return await fn(SqlModerationRepository(session), session)

    return anyio.run(go)


def report(make_session, listing_id, reporter, reason="suspicious"):
    return call(make_session, lambda repo, _: repo.report(listing_id, reporter, reason, None))


def act(make_session, listing_id, mod, action, before, after, note=None):
    async def fn(repo, session):
        target = await session.get(Listing, listing_id)
        closed = await repo.act(ListingAction(target, mod, action, before, after, note))
        # The route builds its response from the same object right after; reading it must
        # not need lazy IO (MissingGreenlet in an async session).
        assert (target.status, target.updated_at is not None) == (after, True)
        return closed

    return call(make_session, fn)


def test_queue_groups_open_reports_oldest_first(make_session, db, world):
    report(make_session, world.second, world.alice)
    report(make_session, world.first, world.alice)
    report(make_session, world.second, world.carol, "duplicate")
    with pytest.raises(Conflict):
        report(make_session, world.second, world.alice)  # one open report each
    rows = call(make_session, lambda repo, _: repo.queue())
    assert [(x.id, len(reports)) for x, _, reports in rows] == [
        (world.second, 2), (world.first, 1),
    ]
    assert rows[0][1].display_name == "Bob"


def test_an_action_closes_reports_notifies_and_audits(make_session, db, world):
    report(make_session, world.first, world.alice)
    report(make_session, world.first, world.carol)
    assert act(make_session, world.first, world.mod, "hide", "active", "hidden", "Scam") == 2
    assert one(db, "SELECT status FROM listings WHERE id = %s", world.first) == "hidden"
    assert db.execute("SELECT DISTINCT status, resolution FROM reports").fetchall() == [
        ("actioned", "hide"),
    ]
    assert one(db, "SELECT kind FROM notifications WHERE user_id = %s", world.owner) == (
        "listing_moderated"
    )
    assert one(db, "SELECT details FROM audit_events WHERE action = 'listing.hide'") == {
        "from": "active", "to": "hidden", "reports": 2, "note": "Scam",
    }
    assert call(make_session, lambda repo, _: repo.status_before_hidden(world.first)) == "active"
    with pytest.raises(Conflict):  # what the route saw is stale now
        act(make_session, world.first, world.mod, "hide", "active", "hidden")


def test_removing_closes_open_claims(make_session, db, world):
    claim = one(db, "INSERT INTO claims (listing_id, claimant_id, proof) VALUES (%s, %s,"
                " 'The case has a sticker of a red fox.') RETURNING id", world.first, world.alice)
    act(make_session, world.first, world.mod, "hide", "active", "hidden")
    act(make_session, world.first, world.mod, "remove", "hidden", "removed")
    assert one(db, "SELECT status FROM claims WHERE id = %s", claim) == "closed"
    assert one(db, "SELECT count(*) FROM notifications WHERE claim_id = %s", claim) == 1


def test_dismiss_and_suspend_are_audited(make_session, db, world):
    report(make_session, world.first, world.alice)
    assert call(make_session, lambda repo, _: repo.dismiss(world.first, world.mod, None)) == 1
    assert call(make_session, lambda repo, _: repo.dismiss(world.first, world.mod, None)) == 0

    async def suspend(repo, session):
        return await repo.set_user_status(
            await session.get(User, world.carol), "suspended", world.mod, "Spam"
        )

    assert call(make_session, suspend).status == "suspended"
    log = call(make_session, lambda repo, _: repo.audit_log())
    assert [(e.action, name) for e, name in log] == [
        ("user.suspend", "Mod"), ("report.dismiss", "Mod"),
    ]
    assert [e.action for e, _ in call(make_session, lambda r, _: r.audit_log(world.carol))] == [
        "user.suspend",
    ]
    db.execute("DELETE FROM users WHERE id = %s", (world.mod,))
    assert {name for _, name in call(make_session, lambda repo, _: repo.audit_log())} == {None}


def test_the_database_refuses_bad_values(db, world):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO reports (listing_id, reporter_id, reason) VALUES (%s, %s, 'spam')",
                   (world.first, world.alice))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE users SET status = 'banned' WHERE id = %s", (world.alice,))
    assert one(db, "SELECT status FROM users WHERE id = %s", world.alice) == "active"
