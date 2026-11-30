"""When the api queues matching (AC-04, FR-012), against the in-memory backend."""

import time
import uuid

import anyio
import pytest

from app.matching import RQMatchQueue
from tests.web import create, image_bytes

pytestmark = pytest.mark.usefixtures("backend")


def published(browser) -> uuid.UUID:
    listing = create(browser)
    assert browser.post(f"/listings/{listing['id']}/publish").status_code == 200
    return uuid.UUID(listing["id"])


def test_publishing_queues_matching(alice, backend):
    listing_id = published(alice)
    assert backend.matching.queued == [listing_id]


def test_drafts_are_not_matched(alice, backend):
    listing = create(alice)
    alice.patch(f"/listings/{listing['id']}", {"area": "Gym"})
    assert alice.upload(listing["id"], data=image_bytes()).status_code == 201
    assert backend.matching.queued == []


def test_editing_an_active_listing_queues_it_again(alice, backend):
    listing_id = published(alice)
    assert alice.patch(f"/listings/{listing_id}", {"area": "Gym"}).status_code == 200
    assert backend.matching.queued == [listing_id, listing_id]


def test_an_edit_that_changes_nothing_queues_nothing(alice, backend):
    listing_id = published(alice)
    assert alice.patch(f"/listings/{listing_id}", {}).status_code == 200
    assert backend.matching.queued == [listing_id]


def test_adding_or_removing_a_photo_on_an_active_listing_queues_it(alice, backend):
    listing_id = published(alice)
    photo = alice.upload(listing_id, data=image_bytes()).json()
    assert alice.delete(f"/listings/{listing_id}/photos/{photo['id']}").status_code == 204
    assert backend.matching.queued == [listing_id] * 3


def test_withdrawing_queues_nothing(alice, backend):
    listing_id = published(alice)
    assert alice.post(f"/listings/{listing_id}/withdraw").status_code == 200
    assert backend.matching.queued == [listing_id]


def test_a_failed_request_queues_nothing(alice, bob, backend):
    listing_id = published(alice)
    assert bob.patch(f"/listings/{listing_id}", {"area": "Gym"}).status_code == 404
    assert alice.patch(f"/listings/{listing_id}", {"area": ""}).status_code == 422
    assert backend.matching.queued == [listing_id]


def test_queueing_never_fails_the_request():
    """Redis down: the enqueue is logged and dropped, quickly."""
    queue = RQMatchQueue("redis://127.0.0.1:1/0")
    started = time.monotonic()
    anyio.run(queue.listing_changed, uuid.uuid4())
    assert time.monotonic() - started < 5
