"""The claim repository against the real schema: the rules a race could break
are held by the database, not only by the route."""

import anyio
import psycopg
import pytest

from app.claims.repository import Change, Conflict, SqlClaimRepository
from app.models import Claim, Listing

pytestmark = pytest.mark.integration

PROOF = "Sticker of a red fox under the base."


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def user(db, name):
    return one(db, "INSERT INTO users (id, email, display_name, password_hash)"
               " VALUES (gen_random_uuid(), %s, %s, 'h') RETURNING id",
               f"{name}@example.com", name.title())


@pytest.fixture
def world(db):
    w = type("World", (), {})()
    w.owner, w.alice, w.carol = user(db, "bob"), user(db, "alice"), user(db, "carol")
    w.listing = one(
        db,
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status) VALUES (gen_random_uuid(), %s, 'found',"
        " 'Blue bottle', 'Steel bottle by the desk.', 'accessories', 'Library', now(), now(),"
        " 'active') RETURNING id",
        w.owner,
    )
    return w


def repo_call(make_session, fn):
    async def go():
        async with make_session() as session:
            repo = SqlClaimRepository(session)
            return await fn(repo, session)

    return anyio.run(go)


def create(make_session, w, claimant):
    async def fn(repo, session):
        listing = await session.get(Listing, w.listing)
        return (await repo.create(listing, claimant, PROOF, None)).id

    return repo_call(make_session, fn)


def change(make_session, claim_id, actor, action, status, **extra):
    async def fn(repo, session):
        claim = await session.get(Claim, claim_id)
        return await repo.apply(Change(claim=claim, actor_id=actor, action=action,
                                       status=status, **extra))

    return repo_call(make_session, fn)


def test_create_notifies_the_owner_and_audits(make_session, db, world):
    claim_id = create(make_session, world, world.alice)
    assert db.execute("SELECT user_id, kind FROM notifications WHERE claim_id = %s",
                      (claim_id,)).fetchall() == [(world.owner, "claim_received")]
    assert one(db, "SELECT action FROM audit_events WHERE target_id = %s", claim_id) == (
        "claim.create"
    )
    with pytest.raises(Conflict):
        create(make_session, world, world.alice)  # one open claim each


def test_accept_moves_the_listing_and_only_once(make_session, db, world):
    first = create(make_session, world, world.alice)
    second = create(make_session, world, world.carol)
    change(make_session, first, world.owner, "accept", "accepted",
           listing_status=("active", "claim_pending"), notify=[world.alice], audit={})
    assert one(db, "SELECT status FROM listings WHERE id = %s", world.listing) == "claim_pending"
    # The route would refuse this; the listing check and the unique index refuse it too.
    with pytest.raises(Conflict):
        change(make_session, second, world.owner, "accept", "accepted",
               listing_status=("active", "claim_pending"))
    with pytest.raises(Conflict):
        change(make_session, second, world.owner, "accept", "accepted")
    assert one(db, "SELECT status FROM claims WHERE id = %s", second) == "pending"
    events = db.execute("SELECT from_status, to_status FROM listing_events"
                        " WHERE listing_id = %s", (world.listing,)).fetchall()
    assert events == [("active", "claim_pending")]


def test_a_stale_status_is_a_conflict(make_session, db, world):
    claim_id = create(make_session, world, world.alice)
    db.execute("UPDATE claims SET status = 'withdrawn' WHERE id = %s", (claim_id,))

    async def fn(repo, session):
        claim = await session.get(Claim, claim_id)
        session.expunge(claim)
        claim.status = "pending"  # what the route saw before the claimant withdrew
        await repo.apply(Change(claim=claim, actor_id=world.owner, action="accept",
                                status="accepted"))

    with pytest.raises(Conflict):
        repo_call(make_session, fn)
    assert one(db, "SELECT status FROM claims WHERE id = %s", claim_id) == "withdrawn"


def test_resolve_closes_the_others_and_keeps_the_thread(make_session, db, world):
    first = create(make_session, world, world.alice)
    second = create(make_session, world, world.carol)
    change(make_session, first, world.owner, "accept", "accepted",
           listing_status=("active", "claim_pending"))
    change(make_session, first, world.alice, "resolve", "resolved",
           listing_status=("claim_pending", "resolved"), message="Picked it up, thanks!",
           notify=[world.owner], close_others=True)
    assert one(db, "SELECT status FROM claims WHERE id = %s", second) == "closed"
    assert one(db, "SELECT status FROM listings WHERE id = %s", world.listing) == "resolved"
    assert db.execute("SELECT user_id, kind FROM notifications WHERE claim_id = %s"
                      " ORDER BY created_at, kind", (second,)).fetchall() == [
        (world.owner, "claim_received"), (world.carol, "claim_update"),
    ]
    assert one(db, "SELECT body FROM claim_messages WHERE claim_id = %s", first) == (
        "Picked it up, thanks!"
    )


def test_deleting_the_claimant_releases_the_listing(make_session, db, world):
    claim_id = create(make_session, world, world.alice)
    change(make_session, claim_id, world.owner, "accept", "accepted",
           listing_status=("active", "claim_pending"), message="Yes, that's it.")

    async def release(repo, session):
        return await repo.release_for_claimant(world.alice)

    assert repo_call(make_session, release) == 1
    db.execute("DELETE FROM users WHERE id = %s", (world.alice,))
    assert one(db, "SELECT status FROM listings WHERE id = %s", world.listing) == "active"
    assert one(db, "SELECT count(*) FROM claims") == 0
    # Audit records outlive the claim and lose only the actor.
    assert db.execute("SELECT actor_id, target_id FROM audit_events WHERE action ="
                      " 'claim.create'").fetchall() == [(None, claim_id)]


def test_a_deleted_author_leaves_an_anonymous_message(make_session, db, world):
    claim_id = create(make_session, world, world.alice)
    change(make_session, claim_id, world.carol, "message", "pending", message="Moderator note")
    db.execute("DELETE FROM users WHERE id = %s", (world.carol,))
    assert one(db, "SELECT author_id FROM claim_messages WHERE claim_id = %s", claim_id) is None


def test_the_database_refuses_bad_claims(db, world):
    for status, proof in [("pending", "short"), ("maybe", PROOF)]:
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("INSERT INTO claims (listing_id, claimant_id, status, proof)"
                       " VALUES (%s, %s, %s, %s)", (world.listing, world.alice, status, proof))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO notifications (user_id, kind, listing_id) VALUES (%s, 'spam', %s)",
                   (world.alice, world.listing))
    # A finished claim does not count against a new one.
    db.execute("INSERT INTO claims (listing_id, claimant_id, status, proof)"
               " VALUES (%s, %s, 'rejected', %s), (%s, %s, 'pending', %s)",
               (world.listing, world.alice, PROOF, world.listing, world.alice, PROOF))
    assert one(db, "SELECT count(*) FROM claims") == 2
