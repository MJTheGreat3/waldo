"""Browsing and searching public listings (FR-009, FR-010) against the in-memory
backend. Stemming and ranking need Postgres: tests/integration/test_browse_pg.py."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from app.listings.repository import prefix_query
from tests.web import NOW, create

pytestmark = pytest.mark.usefixtures("backend")


def publish(browser, **overrides):
    listing = create(browser, **overrides)
    r = browser.post(f"/listings/{listing['id']}/publish")
    assert r.status_code == 200, r.text
    return r.json()


def browse(**params):
    """As a visitor: no session at all."""
    r = TestClient(main.app).get("/listings", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def titles(page):
    return [x["title"] for x in page["items"]]


def iso(delta):
    return (NOW + delta).isoformat()


# Who sees what


def test_visitors_see_active_listings_newest_first(alice, bob):
    publish(alice, title="Blue water bottle")
    publish(bob, title="Black umbrella")
    page = browse()
    assert titles(page) == ["Black umbrella", "Blue water bottle"]
    assert page["total"] == 2
    assert page["page"] == 1
    assert page["page_size"] == 20


def test_drafts_and_withdrawn_listings_are_left_out(alice):
    create(alice, title="Still a draft")
    gone = publish(alice, title="Withdrawn bottle")
    alice.post(f"/listings/{gone['id']}/withdraw")
    publish(alice, title="Open bottle")
    assert titles(browse()) == ["Open bottle"]


def test_results_carry_photos_but_never_the_owner(alice):
    publish(alice)
    item = browse()["items"][0]
    assert "owner_id" not in item
    assert item["is_owner"] is False
    assert len(item["photos"]) == 1
    assert item["photos"][0]["thumb_url"].endswith("/thumb")


def test_the_owner_sees_which_results_are_theirs(alice, bob):
    publish(alice, title="Alice's bottle")
    publish(bob, title="Bob's umbrella")
    mine = {x["title"]: x["is_owner"] for x in alice.get("/listings").json()["items"]}
    assert mine == {"Alice's bottle": True, "Bob's umbrella": False}


def test_an_empty_site_is_an_empty_page():
    assert browse() == {"items": [], "total": 0, "page": 1, "page_size": 20}


# Filters


def test_filter_by_kind_and_category(alice):
    publish(alice, kind="lost", category="keys", title="Lost keys")
    publish(alice, kind="found", category="keys", title="Found keys")
    publish(alice, kind="found", category="bags", title="Found bag")
    assert titles(browse(kind="found")) == ["Found bag", "Found keys"]
    assert titles(browse(kind="found", category="keys")) == ["Found keys"]
    assert titles(browse(category="bags")) == ["Found bag"]


def test_area_matches_any_part_in_any_case(alice):
    publish(alice, area="Library, ground floor", title="Library bottle")
    publish(alice, area="Main gym", title="Gym bottle")
    assert titles(browse(area="library")) == ["Library bottle"]
    assert titles(browse(area="GROUND")) == ["Library bottle"]
    assert titles(browse(area="pool")) == []


def test_date_range_finds_listings_that_overlap_it(alice):
    # Lost between 5 and 3 days ago.
    publish(
        alice,
        title="Old bottle",
        occurred_from=iso(-timedelta(days=5)),
        occurred_to=iso(-timedelta(days=3)),
    )
    assert titles(browse(**{"from": iso(-timedelta(days=4))})) == ["Old bottle"]
    assert titles(browse(to=iso(-timedelta(days=4)))) == ["Old bottle"]
    assert titles(browse(**{"from": iso(-timedelta(days=2))})) == []
    assert titles(browse(to=iso(-timedelta(days=6)))) == []
    window = {"from": iso(-timedelta(days=7)), "to": iso(-timedelta(days=6))}
    assert titles(browse(**window)) == []


def test_search_needs_every_word_and_matches_word_starts(alice):
    publish(alice, title="Blue water bottle", description="Steel, with a dented lid.")
    publish(alice, title="Blue umbrella", description="Folding, with a wooden handle.")
    assert titles(browse(q="blue")) == ["Blue umbrella", "Blue water bottle"]
    assert titles(browse(q="blue bott")) == ["Blue water bottle"]
    assert titles(browse(q="wooden")) == ["Blue umbrella"]
    assert titles(browse(q="red")) == []


def test_empty_boxes_mean_no_filter(alice):
    publish(alice)
    assert browse(q="", area="  ")["total"] == 1


def test_filters_combine(alice):
    publish(alice, kind="lost", area="Library", title="Lost in library")
    publish(alice, kind="found", area="Library", title="Found in library")
    publish(alice, kind="lost", area="Gym", title="Lost in gym")
    assert titles(browse(kind="lost", area="library", q="lost")) == ["Lost in library"]


# Sorting and pages


def test_oldest_first(alice):
    for title in ("First bottle", "Second bottle", "Third bottle"):
        publish(alice, title=title)
    assert titles(browse(sort="oldest")) == ["First bottle", "Second bottle", "Third bottle"]


def test_relevance_without_words_falls_back_to_newest(alice):
    publish(alice, title="First bottle")
    publish(alice, title="Second bottle")
    assert titles(browse(sort="relevance")) == ["Second bottle", "First bottle"]


def test_pages_split_the_results_and_keep_the_total(alice):
    for i in range(5):
        publish(alice, title=f"Bottle number {i}")
    first = browse(page_size=2)
    second = browse(page_size=2, page=2)
    last = browse(page_size=2, page=3)
    beyond = browse(page_size=2, page=4)
    assert titles(first) == ["Bottle number 4", "Bottle number 3"]
    assert titles(second) == ["Bottle number 2", "Bottle number 1"]
    assert titles(last) == ["Bottle number 0"]
    assert beyond["items"] == []
    assert {p["total"] for p in (first, second, last, beyond)} == {5}


# Bad input


@pytest.mark.parametrize(
    "params",
    [
        {"kind": "stolen"},
        {"category": "furniture"},
        {"sort": "cheapest"},
        {"page": 0},
        {"page": 501},
        {"page_size": 0},
        {"page_size": 51},
        {"q": "x" * 101},
        {"area": "x" * 101},
        {"from": "yesterday"},
        {"from": "2026-11-01T10:00:00"},
        {"from": iso(-timedelta(days=1)), "to": iso(-timedelta(days=2))},
    ],
)
def test_bad_parameters_are_rejected(params):
    r = TestClient(main.app).get("/listings", params=params)
    assert r.status_code == 422, r.text


# The search box text, turned into a tsquery


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Blue bott", "blue:* & bott:*"),
        ("  keys  ", "keys:*"),
        ("café", "café:*"),
        ("id-card #42", "id:* & card:* & 42:*"),
        ("snake_case", "snake:* & case:*"),
        # tsquery operators are dropped, never passed through.
        ("a & (b | !c):*", "a:* & b:* & c:*"),
        ("'; DROP TABLE listings; --", "drop:* & table:* & listings:*"),
        ("!!!", None),
        ("", None),
        ("one two three four five six seven eight nine ten", "one:* & two:* & three:* & four:*"
         " & five:* & six:* & seven:* & eight:*"),
    ],
)
def test_prefix_query(text, expected):
    assert prefix_query(text) == expected
