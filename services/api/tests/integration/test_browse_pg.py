"""Browse and search against the real schema: stemming, ranking, escaping, paging
and speed with the 10,000 listings NFR-001 talks about."""

import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app import main
from app.accounts.deps import get_redis
from app.db import get_db
from app.listings.repository import SqlListingRepository
from app.listings.schemas import BrowseQuery
from app.settings import Settings, get_settings

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


@pytest.fixture
def db(database_url):
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.owner = conn.execute(
            "INSERT INTO users (id, email, display_name, password_hash)"
            " VALUES (gen_random_uuid(), 'owner@example.com', 'Owner', 'h') RETURNING id"
        ).fetchone()[0]
        yield conn


def add(conn, title, *, description="Nothing special to say about this one.", area="Library",
        kind="lost", category="other", status="active", age=timedelta(hours=1),
        occurred=(timedelta(days=2), timedelta(days=1))):
    """Insert a listing published `age` ago that happened `occurred` days ago."""
    return conn.execute(
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status, published_at)"
        " VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (conn.owner, kind, title, description, category, area, NOW - occurred[0],
         NOW - occurred[1], status, NOW - age if status != "draft" else None),
    ).fetchone()[0]


async def browse(make_session, **params):
    async with make_session() as session:
        items, total = await SqlListingRepository(session).browse(BrowseQuery(**params))
    return [x.title for x in items], total


@pytest.mark.anyio
async def test_words_match_by_stem_and_by_prefix(db, make_session):
    add(db, "Blue water bottles")
    add(db, "Keys lost while running", description="A ring of three keys, lost on the track.")
    assert await browse(make_session, q="bottle") == (["Blue water bottles"], 1)
    assert await browse(make_session, q="BOTT") == (["Blue water bottles"], 1)
    assert await browse(make_session, q="run") == (["Keys lost while running"], 1)
    assert await browse(make_session, q="track keys") == (["Keys lost while running"], 1)
    assert await browse(make_session, q="red bottle") == ([], 0)


@pytest.mark.anyio
async def test_stopwords_alone_do_not_hide_everything(db, make_session):
    add(db, "Black umbrella")
    assert (await browse(make_session, q="the"))[1] == 1
    assert await browse(make_session, q="the umbrella") == (["Black umbrella"], 1)
    assert (await browse(make_session, q="?!"))[1] == 1


@pytest.mark.anyio
async def test_title_matches_rank_above_area_and_description(db, make_session):
    add(db, "Black umbrella", age=timedelta(days=3))
    add(db, "Grey coat", area="Umbrella stand, main hall", age=timedelta(days=2))
    add(db, "Blue bag", description="A bag with a small umbrella inside it.", age=timedelta(days=1))
    titles, _ = await browse(make_session, q="umbrella")
    assert titles == ["Black umbrella", "Grey coat", "Blue bag"]
    # Newest first still applies when asked for.
    titles, _ = await browse(make_session, q="umbrella", sort="newest")
    assert titles == ["Blue bag", "Grey coat", "Black umbrella"]


@pytest.mark.anyio
async def test_area_wildcards_are_taken_literally(db, make_session):
    add(db, "Room bottle", area="Room 1_2")
    add(db, "Other bottle", area="Room 152")
    assert await browse(make_session, area="1_2") == (["Room bottle"], 1)
    assert await browse(make_session, area="%") == ([], 0)
    assert (await browse(make_session, area="room"))[1] == 2


@pytest.mark.anyio
async def test_only_active_listings_with_every_filter(db, make_session):
    add(db, "Draft keys", category="keys", status="draft")
    add(db, "Pending keys", category="keys", status="claim_pending")
    add(db, "Closed keys", category="keys", status="closed")
    add(db, "Found keys", category="keys", kind="found")
    add(db, "Lost keys", category="keys", occurred=(timedelta(days=10), timedelta(days=8)))
    add(db, "Lost bag", category="bags")
    assert (await browse(make_session))[1] == 3
    assert await browse(make_session, kind="found") == (["Found keys"], 1)
    # The range is inclusive at both ends.
    edge = NOW - timedelta(days=8)
    assert await browse(make_session, category="keys", kind="lost", from_=edge) == (
        ["Lost keys"], 1)
    assert await browse(make_session, category="keys", to=edge - timedelta(seconds=1)) == (
        ["Lost keys"], 1)


@pytest.mark.anyio
async def test_pages_never_repeat_or_skip_listings_published_together(db, make_session):
    ids = {add(db, f"Bottle {i}", age=timedelta(hours=1)) for i in range(7)}
    seen = []
    for page in range(1, 5):
        async with make_session() as session:
            items, total = await SqlListingRepository(session).browse(
                BrowseQuery(page=page, page_size=2)
            )
        assert total == 7
        seen += [x.id for x in items]
    assert len(seen) == 7
    assert set(seen) == ids


@pytest.mark.anyio
async def test_ten_thousand_listings_search_fast(db, make_session):
    """NFR-001: under 2 s at the 95th percentile with 10,000 listings. Each query
    here gets half that, timed from the repository, so slow CI has some room."""
    words = ["bottle", "umbrella", "keys", "wallet", "phone", "jacket", "laptop", "card"]
    db.execute(
        "INSERT INTO listings (id, owner_id, kind, title, description, category, area,"
        " occurred_from, occurred_to, status, published_at)"
        " SELECT gen_random_uuid(), %s,"
        "  (ARRAY['lost','found'])[1 + i %% 2],"
        "  'Item ' || i || ' ' || (%s::text[])[1 + i %% 8],"
        "  'A description of item number ' || i || ' with a few more words in it.',"
        "  (ARRAY['electronics','keys','bags','accessories'])[1 + i %% 4],"
        "  'Building ' || (i %% 40),"
        "  now() - (i %% 90) * interval '1 day' - interval '1 day',"
        "  now() - (i %% 90) * interval '1 day',"
        "  CASE WHEN i %% 10 = 0 THEN 'closed' ELSE 'active' END,"
        "  now() - i * interval '1 minute'"
        " FROM generate_series(1, 10000) AS i",
        (db.owner, words),
    )
    db.execute("ANALYZE listings")
    queries = [
        {},
        {"q": "umbrella"},
        {"q": "item 42"},
        {"q": "descr", "sort": "oldest"},
        {"kind": "found", "category": "keys", "area": "building 1"},
        {"from_": NOW - timedelta(days=30), "to": NOW - timedelta(days=20), "page": 20},
    ]
    for params in queries:
        start = time.perf_counter()
        _, total = await browse(make_session, **params)
        elapsed = time.perf_counter() - start
        assert total > 0, params
        assert elapsed < 1.0, f"{params} took {elapsed:.2f}s"


@pytest.fixture
def client(make_session, redis_url):
    async def session():
        async with make_session() as s:
            yield s

    async def redis():
        r = Redis.from_url(redis_url)
        try:
            yield r
        finally:
            await r.aclose()

    main.app.dependency_overrides[get_db] = session
    main.app.dependency_overrides[get_redis] = redis
    main.app.dependency_overrides[get_settings] = lambda: Settings(cookie_secure=False)
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_browse_over_http(db, client):
    umbrella = add(db, "Black umbrella", kind="found", area="Lecture hall B")
    add(db, "Blue bottle")
    r = client.get("/listings", params={"q": "umbrel", "kind": "found", "area": "hall"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1
    assert [x["id"] for x in body["items"]] == [str(umbrella)]
    assert "owner_id" not in body["items"][0]
    assert uuid.UUID(body["items"][0]["id"])
