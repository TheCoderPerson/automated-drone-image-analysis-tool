"""Tests for ShadowTimeSolver - traced shadow azimuth -> capture time."""

from datetime import datetime, timedelta, timezone

import pytest

from core.services.shadow.SolarPosition import get_solar_position
from core.services.shadow.ShadowTimeSolver import (
    solve_time_for_shadow_azimuth,
    _circular_diff_deg,
)

# Mid-latitude test site (Inyo County, CA area).
_LAT, _LON = 36.8, -118.2


def _shadow_azimuth_at(utc):
    """The azimuth a real shadow points along at the test site at ``utc``."""
    _elev, sun_az = get_solar_position(_LAT, _LON, utc)
    return (sun_az + 180.0) % 360.0


def test_circular_diff():
    assert _circular_diff_deg(350.0, 10.0) == pytest.approx(20.0)
    assert _circular_diff_deg(10.0, 350.0) == pytest.approx(20.0)
    assert _circular_diff_deg(180.0, 180.0) == pytest.approx(0.0)


def test_round_trip_recovers_capture_time():
    """A shadow computed for a known moment solves back to that moment."""
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)  # 10:00 PDT
    shadow_az = _shadow_azimuth_at(truth)
    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, shadow_az)
    assert solution is not None
    assert abs((solution.utc - truth).total_seconds()) < 120
    assert not solution.direction_flipped
    assert solution.azimuth_error_deg < 1.0
    assert solution.sun_elevation_deg > 0


def test_solves_even_when_camera_clock_is_hours_wrong():
    """Only the date matters: a claimed time hours off still resolves."""
    truth = datetime(2026, 6, 15, 22, 30, tzinfo=timezone.utc)  # 15:30 PDT
    shadow_az = _shadow_azimuth_at(truth)
    claimed = truth - timedelta(hours=7)  # broken clock
    solution = solve_time_for_shadow_azimuth(_LAT, _LON, claimed, shadow_az)
    assert solution is not None
    assert abs((solution.utc - truth).total_seconds()) < 120


def test_reversed_trace_is_detected_and_flipped():
    """Clicking tip-then-base yields the anti-azimuth; when that direction
    is unmatchable by any daylight sun the solver flips it and says so.

    Uses a near-solar-noon truth: its shadow points north, so the reversed
    trace (south-pointing shadow = northern sun) has no daylight match at
    mid latitudes and only the flipped interpretation fits.
    """
    truth = datetime(2026, 6, 15, 19, 50, tzinfo=timezone.utc)  # ~solar noon
    reversed_az = (_shadow_azimuth_at(truth) + 180.0) % 360.0
    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, reversed_az)
    assert solution is not None
    assert solution.direction_flipped
    assert abs((solution.utc - truth).total_seconds()) < 300


def test_unmatchable_azimuth_returns_none(monkeypatch):
    """When no daylight sun position matches either orientation -> None."""
    import core.services.shadow.ShadowTimeSolver as solver_mod
    # Force "night all day": every sample is below the elevation floor.
    monkeypatch.setattr(solver_mod, 'MIN_SUN_ELEVATION_DEG', 91.0)
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)
    assert solve_time_for_shadow_azimuth(_LAT, _LON, truth, 45.0) is None


def test_winter_date_round_trip():
    """Solar geometry differs by season; a winter date must also invert."""
    truth = datetime(2026, 1, 20, 20, 0, tzinfo=timezone.utc)  # 12:00 PST
    shadow_az = _shadow_azimuth_at(truth)
    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, shadow_az)
    assert solution is not None
    assert abs((solution.utc - truth).total_seconds()) < 120


def test_naive_capture_time_rejected():
    with pytest.raises(ValueError):
        solve_time_for_shadow_azimuth(
            _LAT, _LON, datetime(2026, 6, 15, 17, 0), 45.0)


# ---------------------------------------------------------------------------
# Trace direction: a line has two ends, and in summer both readings are valid
# ---------------------------------------------------------------------------

def test_summer_morning_trace_reports_the_reversed_reading_as_alternate():
    """A correctly traced summer-morning shadow also fits an evening sun
    when read backwards; the solver keeps the as-traced time and carries
    the other one along instead of hiding it."""
    truth = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)  # 08:00 PDT
    solution = solve_time_for_shadow_azimuth(
        _LAT, _LON, truth, _shadow_azimuth_at(truth))

    assert solution is not None
    assert not solution.direction_flipped
    assert abs((solution.utc - truth).total_seconds()) < 120
    assert solution.alternate is not None
    assert solution.alternate.direction_flipped
    assert solution.alternate.alternate is None
    # The other reading is a different part of the day entirely.
    assert abs((solution.alternate.utc - truth).total_seconds()) > 6 * 3600


def test_tip_first_summer_trace_keeps_the_true_time_reachable():
    """Traced tip-first, the same shadow used to be solved - silently and
    confidently - as the evening. The as-traced reading is still returned
    (the solver cannot know which end is the base), but the true time is
    now carried as the alternate."""
    truth = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)  # 08:00 PDT
    tip_first_az = (_shadow_azimuth_at(truth) + 180.0) % 360.0

    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, tip_first_az)

    assert solution is not None
    assert not solution.direction_flipped
    assert abs((solution.utc - truth).total_seconds()) > 6 * 3600  # evening
    assert solution.alternate is not None
    assert solution.alternate.direction_flipped
    assert abs((solution.alternate.utc - truth).total_seconds()) < 120


def test_no_alternate_when_only_one_reading_fits():
    """Near solar noon the reversed reading needs a northern sun, which
    never happens at this latitude: there is one answer and no alternate."""
    truth = datetime(2026, 6, 15, 19, 50, tzinfo=timezone.utc)  # ~solar noon
    solution = solve_time_for_shadow_azimuth(
        _LAT, _LON, truth, _shadow_azimuth_at(truth))

    assert solution is not None
    assert not solution.direction_flipped
    assert solution.alternate is None


def test_no_alternate_in_winter():
    """The winter sun sweeps well under 180 degrees of azimuth, so no
    shadow line can be read both ways."""
    truth = datetime(2026, 1, 20, 17, 0, tzinfo=timezone.utc)  # 09:00 PST
    solution = solve_time_for_shadow_azimuth(
        _LAT, _LON, truth, _shadow_azimuth_at(truth))

    assert solution is not None
    assert abs((solution.utc - truth).total_seconds()) < 120
    assert solution.alternate is None


def test_reversed_only_trace_has_no_alternate():
    """When only the flipped reading fits it is the result, not an alternate."""
    truth = datetime(2026, 6, 15, 19, 50, tzinfo=timezone.utc)  # ~solar noon
    reversed_az = (_shadow_azimuth_at(truth) + 180.0) % 360.0

    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, reversed_az)

    assert solution is not None
    assert solution.direction_flipped
    assert solution.alternate is None


def test_alternate_requires_the_sun_to_actually_reach_the_azimuth(monkeypatch):
    """A reversed reading the sun only gets *near* is not a second answer.

    Late on a June morning the sun stands around azimuth 125. Read
    backwards, that shadow needs a sun at 305 - a few degrees past where
    the sun sets that day. The loose acceptance window would still take it
    (as the last light before sunset), which is exactly the kind of
    alternate that must not be put in front of the operator.
    """
    import core.services.shadow.ShadowTimeSolver as solver_mod

    truth = datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc)
    while get_solar_position(_LAT, _LON, truth)[1] < 124.0:
        truth += timedelta(minutes=5)
    shadow_az = _shadow_azimuth_at(truth)

    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, shadow_az)

    assert solution is not None
    assert abs((solution.utc - truth).total_seconds()) < 120
    assert solution.alternate is None

    # Proof that the reversed reading was inside the loose window and was
    # turned down on its residual, not simply absent.
    monkeypatch.setattr(solver_mod, 'ALTERNATE_MAX_AZIMUTH_ERROR_DEG',
                        solver_mod.MAX_AZIMUTH_ERROR_DEG)
    loose = solve_time_for_shadow_azimuth(_LAT, _LON, truth, shadow_az)
    assert loose.alternate is not None
    assert loose.alternate.azimuth_error_deg > 2.0


def test_exact_reversed_reading_outranks_an_approximate_as_traced_one():
    """A late-morning June shadow clicked tip-first.

    Read as traced it needs a sun at ~305 degrees, a few degrees past that
    day's sunset azimuth: the loose acceptance window takes it as the last
    light before sunset, eight hours from the truth. Read the other way it
    is an exact match. The exact reading is the answer, and the
    approximate one is not offered at all.
    """
    truth = datetime(2026, 6, 15, 16, 0, tzinfo=timezone.utc)
    while get_solar_position(_LAT, _LON, truth)[1] < 124.0:
        truth += timedelta(minutes=5)
    tip_first_az = (_shadow_azimuth_at(truth) + 180.0) % 360.0

    solution = solve_time_for_shadow_azimuth(_LAT, _LON, truth, tip_first_az)

    assert solution is not None
    assert solution.direction_flipped
    assert abs((solution.utc - truth).total_seconds()) < 120
    assert solution.azimuth_error_deg < 1.0
    assert solution.alternate is None


def test_tip_first_traces_through_a_summer_day_always_find_the_true_time():
    """Every tip-first trace from mid-morning to mid-afternoon puts the
    true time either first or as the offered alternate - never behind an
    approximate-only reading."""
    t = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)      # 08:00 PDT
    end = datetime(2026, 6, 16, 0, 0, tzinfo=timezone.utc)     # 17:00 PDT
    while t < end:
        _elev, sun_az = get_solar_position(_LAT, _LON, t)
        solution = solve_time_for_shadow_azimuth(_LAT, _LON, t, sun_az)
        assert solution is not None, t
        offered = [solution] + ([solution.alternate] if solution.alternate else [])
        assert all(s.azimuth_error_deg <= 2.0 for s in offered), t
        assert min(abs((s.utc - t).total_seconds()) for s in offered) < 300, t
        t += timedelta(minutes=30)
