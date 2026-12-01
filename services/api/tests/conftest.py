"""Fixtures for the listing and photo endpoint tests. Modules opt in with
`pytestmark = pytest.mark.usefixtures("backend")` or by asking for a browser."""

import pytest

from app import main
from app.accounts.deps import get_redis, get_repo
from app.admin.repository import get_admin
from app.claims.repository import get_claims
from app.listings.routes import get_listings
from app.matches.routes import get_matches
from app.matching import get_match_queue
from app.moderation.repository import get_moderation
from app.notifications.routes import get_notifications
from app.photos.deps import get_photos
from app.photos.storage import get_store
from app.settings import get_settings
from tests.web import Backend, Browser


@pytest.fixture
def backend():
    b = Backend()
    overrides = main.app.dependency_overrides
    overrides[get_repo] = lambda: b.users
    overrides[get_listings] = lambda: b.listings
    overrides[get_photos] = lambda: b.photos
    overrides[get_store] = lambda: b.store
    overrides[get_redis] = lambda: b.redis
    overrides[get_settings] = lambda: b.settings
    overrides[get_match_queue] = lambda: b.matching
    overrides[get_matches] = lambda: b.matches
    overrides[get_notifications] = lambda: b.notifications
    overrides[get_claims] = lambda: b.claims
    overrides[get_admin] = lambda: b.admin
    overrides[get_moderation] = lambda: b.moderation
    yield b
    overrides.clear()


@pytest.fixture
def alice(backend):
    return Browser("alice", backend)


@pytest.fixture
def bob(backend):
    return Browser("bob", backend)
