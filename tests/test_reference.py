"""Tests for the station-history maths (providers/reference.py)."""

import random
from datetime import date, timedelta

import pytest

from custom_components.hydro_monitor.providers.reference import (
    HISTORY_CLASS_OPTIONS,
    MIN_DAYS,
    PERCENTILE_POINTS,
    build_reference,
    from_dict,
    history_class,
    rank,
    reliable_up_to,
    to_dict,
)


def _series(days: int = 4000, seed: int = 1) -> list[tuple[date, float]]:
    random.seed(seed)
    start = date(2013, 1, 1)

    return [
        (start + timedelta(days=index), random.lognormvariate(5, 0.5))
        for index in range(days)
    ]


def _reference(days: int = 4000):
    reference = build_reference(_series(days), quantity="HIXnJ", unit="cm")
    assert reference is not None

    return reference


def test_the_table_describes_the_series() -> None:
    values = _series()
    reference = _reference()

    assert reference.days == 4000
    assert reference.start == date(2013, 1, 1)
    assert reference.end == date(2013, 1, 1) + timedelta(days=3999)
    assert reference.years == pytest.approx(10.9, abs=0.05)
    assert reference.minimum == min(v for _d, v in values)
    assert reference.maximum == max(v for _d, v in values)
    assert dict(values)[reference.maximum_date] == reference.maximum
    assert reference.quantity == "HIXnJ" and reference.unit == "cm"
    assert reference.percentiles[0] == (0.0, reference.minimum)
    assert reference.percentiles[-1] == (100.0, reference.maximum)
    assert [p for p, _v in reference.percentiles] == list(PERCENTILE_POINTS)


def test_the_table_is_monotonic() -> None:
    reference = _reference()
    levels = [value for _p, value in reference.percentiles]

    assert levels == sorted(levels)


def test_median_matches_the_exact_median() -> None:
    import statistics

    values = [v for _d, v in _series()]

    assert _reference().median == pytest.approx(statistics.median(values))


def test_a_series_shorter_than_three_years_gives_nothing() -> None:
    assert build_reference(_series(MIN_DAYS - 1), quantity="Q", unit="m³/s") is None
    assert build_reference(_series(MIN_DAYS), quantity="Q", unit="m³/s") is not None


def test_rank_is_the_share_of_lower_days() -> None:
    """Test the rank agrees with a direct count (non-exceedance, 8 = low water)."""
    values = [v for _d, v in _series()]
    reference = _reference()

    for probe in (60.0, 100.0, 148.0, 250.0, 500.0):
        direct = 100 * sum(v < probe for v in values) / len(values)
        assert rank(reference, probe) == pytest.approx(direct, abs=0.6)


def test_rank_is_monotonic_and_bounded() -> None:
    reference = _reference()
    ranks = [rank(reference, value) for value in range(0, 800, 5)]
    ranks.append(rank(reference, reference.maximum + 1))

    assert ranks == sorted(ranks)
    assert ranks[0] == 0.0 and ranks[-1] == 100.0
    assert rank(reference, reference.minimum - 1) == 0.0
    assert rank(reference, reference.minimum) == 0.0
    assert rank(reference, reference.maximum) == 100.0
    assert rank(reference, reference.maximum * 2) == 100.0
    assert rank(reference, reference.median) == pytest.approx(50.0)


def test_rank_with_a_plateau_of_equal_values() -> None:
    """Test a station reporting the same value on many days still ranks sensibly."""
    flat = [(date(2013, 1, 1) + timedelta(days=i), 10.0) for i in range(2000)]
    rising = [(date(2018, 6, 25) + timedelta(days=i), 10.0 + i) for i in range(2000)]
    reference = build_reference([*flat, *rising], quantity="Q", unit="m³/s")

    assert reference is not None
    assert rank(reference, 10.0) == 0.0  # nothing was lower
    assert 40 < rank(reference, 11.0) < 100


@pytest.mark.parametrize(
    ("rank_value", "expected"),
    [
        (0.0, "very_low"),
        (4.99, "very_low"),
        (5.0, "low"),
        (24.9, "low"),
        (25.0, "normal"),
        (74.9, "normal"),
        (75.0, "elevated"),
        (89.9, "elevated"),
        (90.0, "high"),
        (98.9, "high"),
        (99.0, "very_high"),
        (99.89, "very_high"),
        (99.9, "extreme"),
        (100.0, "extreme"),
    ],
)
def test_classes(rank_value: float, expected: str) -> None:
    assert history_class(rank_value) == expected
    assert expected in HISTORY_CLASS_OPTIONS


def test_class_options_run_from_low_to_extreme() -> None:
    assert HISTORY_CLASS_OPTIONS == [
        "very_low",
        "low",
        "normal",
        "elevated",
        "high",
        "very_high",
        "extreme",
    ]


@pytest.mark.parametrize(
    ("days", "expected"),
    [(1095, 99.0), (5000, 99.5), (11000, 99.9), (200, 95.0), (50, 80.0), (5, 50.0)],
)
def test_the_reliable_percentile_follows_the_length(days: int, expected: float) -> None:
    """Test a percentile needs ten days above it: 3 years reach the 99th only."""
    assert reliable_up_to(days) == expected


def test_the_stored_form_round_trips() -> None:
    reference = _reference()

    assert from_dict(to_dict(reference)) == reference


def test_the_stored_form_survives_json() -> None:
    import json

    reference = _reference()

    assert from_dict(json.loads(json.dumps(to_dict(reference)))) == reference


@pytest.mark.parametrize(
    "broken",
    [{}, {"quantity": "Q"}, "x", None, {"percentiles": 5}],
)
def test_an_unusable_stored_form_gives_nothing(broken: object) -> None:
    assert from_dict(broken) is None  # type: ignore[arg-type]
