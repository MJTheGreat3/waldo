"""The settings an admin may change (FR-026), their bounds and their defaults.

A value in the app_settings table overrides the default; without one, the default
applies (for the match thresholds, the worker's own MATCH_* environment settings).
The worker reads the match_* keys at the start of every job, the api the upload
limits at every upload, so a change needs no restart.
"""

import uuid
from dataclasses import dataclass

from app.settings import Settings

MB = 1024 * 1024
# app_settings has no row id of its own; audit events about it point here.
SETTINGS_TARGET = uuid.uuid5(uuid.NAMESPACE_URL, "waldo:settings")


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    help: str
    kind: type
    minimum: float
    maximum: float

    def default(self, settings: Settings) -> float | int:
        return {
            "match_high": 0.75,
            "match_medium": 0.6,
            "match_low": 0.45,
            "match_min_visual": 0.5,
            "max_photos_per_listing": settings.max_photos_per_listing,
            "max_photo_mb": settings.max_photo_bytes // MB,
        }[self.key]


CATALOG = [
    Setting("match_high", "Strong match from", "Score for the strong band, which notifies owners.",
            float, 0.0, 1.0),
    Setting("match_medium", "Possible match from", "Score for the possible band.", float, 0.0, 1.0),
    Setting("match_low", "Weak match from", "Below this a pair is not shown at all.",
            float, 0.0, 1.0),
    Setting("match_min_visual", "Photo similarity needed",
            "Pairs whose photos are less alike than this are never matched.", float, 0.0, 1.0),
    Setting("max_photos_per_listing", "Photos per listing", "SRS 4.1 proposes 5.", int, 1, 10),
    Setting("max_photo_mb", "Photo size limit (MB)", "Per photo, before re-encoding.", int, 1, 10),
]
BY_KEY = {s.key: s for s in CATALOG}


def effective(overrides: dict, settings: Settings) -> dict:
    return {s.key: overrides.get(s.key, s.default(settings)) for s in CATALOG}


def check(values: dict) -> list[str]:
    """Problems with a full set of values, beyond each one's own bounds."""
    problems = []
    if not values["match_high"] > values["match_medium"] > values["match_low"]:
        problems.append("Strong must be above possible, and possible above weak")
    return problems
