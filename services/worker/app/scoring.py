"""Match scores (SRS 7.3): each signal is 0..1 and the score is their weighted sum.

    visual   = best cosine similarity between any photo of one and any of the other
    category = 1 when the categories are the same, else 0
    area     = share of the shorter area description's words found in the other
    time     = 1 when the found item turned up within the lost item's window,
               falling to 0 at the end of the matching window

The weights and thresholds are settings (ADR-007). They are provisional until
they are tuned on the labelled pairs.
"""

import os
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

WORD = re.compile(r"[^\W_]+")
# Words that say nothing about where something was.
STOP = {"the", "a", "an", "of", "in", "on", "at", "near", "by", "and", "floor", "room"}


def _float(name: str, default: float) -> float:
    return float(os.getenv(name, default))


@dataclass(frozen=True)
class Weights:
    visual: float = 0.6
    category: float = 0.15
    area: float = 0.1
    time: float = 0.15


@dataclass(frozen=True)
class Thresholds:
    high: float = 0.75
    medium: float = 0.6
    low: float = 0.45
    # Below this the photos are not the same object, whatever the metadata says. On the
    # evaluation set 0.5 keeps every same-object pair and lets through 2.2% of different
    # ones (0.25 let through 9.5%, mostly look-alikes of the same kind); see ADR-007.
    min_visual: float = 0.5


@dataclass(frozen=True)
class Config:
    weights: Weights = Weights()
    thresholds: Thresholds = Thresholds()
    # How long after a loss a found item still counts as a candidate.
    window: timedelta = timedelta(days=60)
    # A found item reported a little before the loss window is probably a typo in a date.
    slack: timedelta = timedelta(days=1)
    # Bounds the work per job (SRS 7.4): candidates looked at, and matches kept.
    max_candidates: int = 200
    max_matches: int = 50

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            weights=Weights(
                visual=_float("MATCH_WEIGHT_VISUAL", Weights.visual),
                category=_float("MATCH_WEIGHT_CATEGORY", Weights.category),
                area=_float("MATCH_WEIGHT_AREA", Weights.area),
                time=_float("MATCH_WEIGHT_TIME", Weights.time),
            ),
            thresholds=Thresholds(
                high=_float("MATCH_HIGH", Thresholds.high),
                medium=_float("MATCH_MEDIUM", Thresholds.medium),
                low=_float("MATCH_LOW", Thresholds.low),
                min_visual=_float("MATCH_MIN_VISUAL", Thresholds.min_visual),
            ),
            window=timedelta(days=_float("MATCH_WINDOW_DAYS", 60)),
        )

    def with_overrides(self, values: dict) -> "Config":
        """The thresholds an admin set (app_settings, FR-026) on top of these. Unknown keys
        and values that would leave the bands out of order are ignored, so a bad row can
        never stop matching."""
        t = self.thresholds
        candidate = Thresholds(
            high=float(values.get("match_high", t.high)),
            medium=float(values.get("match_medium", t.medium)),
            low=float(values.get("match_low", t.low)),
            min_visual=float(values.get("match_min_visual", t.min_visual)),
        )
        if not 1 >= candidate.high > candidate.medium > candidate.low >= 0:
            return self
        if not 0 <= candidate.min_visual <= 1:
            return self
        return replace(self, thresholds=candidate)


@dataclass(frozen=True)
class Side:
    """What scoring needs to know about one listing."""

    category: str
    area: str
    occurred_from: datetime
    occurred_to: datetime


@dataclass(frozen=True)
class Score:
    visual: float
    category: float
    area: float
    time: float
    score: float
    band: str | None  # None: not a match


def words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.lower()) if w not in STOP}


def area_score(a: str, b: str) -> float:
    """Overlap of the words, so "Library" fully matches "Library 2nd floor"."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def time_score(lost: Side, found: Side, config: Config) -> float:
    """1 if the found window touches the lost window, falling linearly to 0 across `window`."""
    gap = found.occurred_from - lost.occurred_to
    if gap <= timedelta(0):
        return 1.0
    return max(0.0, 1.0 - gap / config.window)


def score(visual: float, lost: Side, found: Side, config: Config) -> Score:
    w, t = config.weights, config.thresholds
    visual = min(1.0, max(0.0, visual))
    category = 1.0 if lost.category == found.category else 0.0
    area = area_score(lost.area, found.area)
    when = time_score(lost, found, config)
    total = w.visual * visual + w.category * category + w.area * area + w.time * when
    total = round(min(1.0, max(0.0, total)), 4)
    band = None
    if visual >= t.min_visual:
        if total >= t.high:
            band = "high"
        elif total >= t.medium:
            band = "medium"
        elif total >= t.low:
            band = "low"
    return Score(round(visual, 4), category, round(area, 4), round(when, 4), total, band)
