from datetime import UTC, datetime, timedelta

import pytest

from app.scoring import Config, Side, area_score, score, time_score

T0 = datetime(2026, 11, 20, 9, tzinfo=UTC)
CONFIG = Config()


def side(category="bags", area="Library 2nd floor", start=T0, hours=2):
    return Side(category, area, start, start + timedelta(hours=hours))


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Library 2nd floor", "library", 1.0),
        ("Library 2nd floor", "Library, 3rd floor", 0.5),
        ("Main gym", "Cafeteria", 0.0),
        ("Near the gym", "the gym", 1.0),
        ("", "Gym", 0.0),
        ("the floor", "Gym", 0.0),
    ],
)
def test_area_score(a, b, expected):
    assert area_score(a, b) == pytest.approx(expected)


def test_time_is_full_when_found_during_or_soon_after_the_loss():
    lost = side()
    assert time_score(lost, side(start=T0 + timedelta(hours=1)), CONFIG) == 1.0
    assert time_score(lost, side(start=T0 - timedelta(hours=1)), CONFIG) == 1.0


def test_time_falls_off_across_the_window():
    lost = side(hours=0)
    halfway = side(start=T0 + CONFIG.window / 2)
    assert time_score(lost, halfway, CONFIG) == pytest.approx(0.5)
    assert time_score(lost, side(start=T0 + CONFIG.window * 2), CONFIG) == 0.0


def test_same_photo_same_place_same_day_is_high():
    s = score(0.9, side(), side(start=T0 + timedelta(hours=1)), CONFIG)
    assert s.band == "high"
    assert s.score == pytest.approx(0.6 * 0.9 + 0.15 + 0.1 + 0.15)


def test_metadata_alone_is_never_a_match():
    """Same category, place and day, but the photos share nothing."""
    s = score(0.1, side(), side(), CONFIG)
    assert s.score >= CONFIG.thresholds.low
    assert s.band is None


def test_a_similar_photo_elsewhere_and_later_is_low_or_medium():
    later = side(category="other", area="Gym", start=T0 + timedelta(days=30))
    s = score(0.8, side(), later, CONFIG)
    assert s.band in {"low", "medium"}


@pytest.mark.parametrize(
    ("visual", "band"), [(1.0, "high"), (0.8, "medium"), (0.6, "low"), (0.4, None), (0.2, None)]
)
def test_bands(visual, band):
    # Different category and area, same time: score = 0.6 * visual + 0.15.
    s = score(visual, side(), side(category="keys", area="Gym"), CONFIG)
    assert s.band == band


def test_scores_stay_in_range():
    s = score(1.7, side(), side(), CONFIG)
    assert s.visual == 1.0
    assert s.score == 1.0


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("MATCH_WEIGHT_VISUAL", "0.5")
    monkeypatch.setenv("MATCH_HIGH", "0.9")
    monkeypatch.setenv("MATCH_WINDOW_DAYS", "30")
    config = Config.from_env()
    assert config.weights.visual == 0.5
    assert config.weights.category == 0.15
    assert config.thresholds.high == 0.9
    assert config.window == timedelta(days=30)


def test_admin_overrides_replace_the_thresholds():
    config = Config().with_overrides({"match_high": 0.9, "match_min_visual": 0.6, "other": 1})
    assert (config.thresholds.high, config.thresholds.medium) == (0.9, 0.6)
    assert config.thresholds.min_visual == 0.6
    assert config.weights == Config().weights


def test_overrides_that_break_the_band_order_are_ignored():
    base = Config()
    assert base.with_overrides({"match_medium": 0.8}) is base  # medium above high
    assert base.with_overrides({"match_low": -0.1}) is base
    assert base.with_overrides({}) == base
