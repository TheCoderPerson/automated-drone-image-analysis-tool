"""Tests for AOISortService - the ordering rules shared by the AOI list and the gallery."""

import pytest

from core.services.image.AOISortService import AOISortService


def _aoi(center=(50, 50), area=100, **extra):
    aoi = {"center": center, "radius": 10, "area": area}
    aoi.update(extra)
    return aoi


def _sort(aois, method, **kwargs):
    """Sort (index, aoi) pairs and return the original indices in order."""
    items = list(enumerate(aois))
    result = AOISortService.sort(items, method, get_aoi=lambda item: item[1], **kwargs)
    return [index for index, _ in result]


# ---------------------------------------------------------------------------
# hue_distance
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("hue1, hue2, expected", [
    (90, 90, 0),
    (10, 30, 20),
    (350, 10, 20),     # shortest way round the wheel
    (0, 180, 180),
    (0, 360, 0),       # 360 is the same hue as 0
    (359.5, 0, 0.5),
])
def test_hue_distance(hue1, hue2, expected):
    assert AOISortService.hue_distance(hue1, hue2) == pytest.approx(expected)
    assert AOISortService.hue_distance(hue2, hue1) == pytest.approx(expected)


# ---------------------------------------------------------------------------
# Basic ordering
# ---------------------------------------------------------------------------

def test_none_method_keeps_order_and_copies():
    items = [(0, _aoi(area=3)), (1, _aoi(area=1))]
    result = AOISortService.sort(items, None, get_aoi=lambda item: item[1])
    assert result == items
    assert result is not items


def test_sort_does_not_modify_input():
    items = [(0, _aoi(area=3)), (1, _aoi(area=1)), (2, _aoi(area=2))]
    snapshot = list(items)
    AOISortService.sort(items, AOISortService.AREA_ASC, get_aoi=lambda item: item[1])
    assert items == snapshot


def test_area_ascending_and_descending():
    aois = [_aoi(area=30), _aoi(area=10), _aoi(area=20)]
    assert _sort(aois, AOISortService.AREA_ASC) == [1, 2, 0]
    assert _sort(aois, AOISortService.AREA_DESC) == [0, 2, 1]


def test_position_sorts():
    aois = [_aoi(center=(50, 5)), _aoi(center=(10, 90)), _aoi(center=(30, 40))]
    assert _sort(aois, AOISortService.X) == [1, 2, 0]
    assert _sort(aois, AOISortService.Y) == [0, 2, 1]


def test_ties_keep_original_order_in_both_directions():
    aois = [_aoi(area=5), _aoi(area=9), _aoi(area=5), _aoi(area=9)]
    assert _sort(aois, AOISortService.AREA_ASC) == [0, 2, 1, 3]
    assert _sort(aois, AOISortService.AREA_DESC) == [1, 3, 0, 2]


# ---------------------------------------------------------------------------
# Missing values always go last
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method, expected", [
    (AOISortService.CONFIDENCE_ASC, [3, 1, 0, 2]),
    (AOISortService.CONFIDENCE_DESC, [1, 3, 0, 2]),
])
def test_missing_confidence_goes_last_in_both_directions(method, expected):
    aois = [_aoi(), _aoi(confidence=90.0), _aoi(confidence=None), _aoi(confidence=10.0)]
    assert _sort(aois, method) == expected


def test_zero_confidence_is_a_value_not_missing():
    aois = [_aoi(), _aoi(confidence=0.0), _aoi(confidence=40.0)]
    assert _sort(aois, AOISortService.CONFIDENCE_ASC) == [1, 2, 0]
    assert _sort(aois, AOISortService.CONFIDENCE_DESC) == [2, 1, 0]


@pytest.mark.parametrize("method, expected", [
    (AOISortService.TEMPERATURE_ASC, [2, 0, 1, 3]),
    (AOISortService.TEMPERATURE_DESC, [0, 2, 1, 3]),
])
def test_missing_temperature_goes_last_in_both_directions(method, expected):
    aois = [_aoi(temperature=20.0), _aoi(temperature=None), _aoi(temperature=-5.0), _aoi()]
    assert _sort(aois, method) == expected


def test_temperature_getter_overrides_aoi_value():
    aois = [_aoi(temperature=1.0), _aoi(temperature=2.0), _aoi(temperature=3.0)]
    cached = {0: 30.0, 1: None, 2: 10.0}
    order = _sort(aois, AOISortService.TEMPERATURE_ASC, get_temperature=lambda item: cached[item[0]])
    assert order == [2, 0, 1]


def test_missing_center_goes_last():
    aois = [{"area": 1}, _aoi(center=(9, 9)), _aoi(center=(1, 1))]
    assert _sort(aois, AOISortService.X) == [2, 1, 0]


# ---------------------------------------------------------------------------
# Color
# ---------------------------------------------------------------------------

def test_color_sort_ranks_by_distance_to_target_hue():
    hues = {0: 10, 1: 120, 2: 240, 3: 350}
    aois = [_aoi() for _ in hues]
    order = _sort(aois, AOISortService.COLOR, target_hue=0, get_hue=lambda item: hues[item[0]])
    # 10 and 350 are both 10 degrees from red; the tie keeps input order.
    assert order == [0, 3, 1, 2]


def test_color_sort_puts_hueless_items_last():
    hues = {0: None, 1: 200, 2: None, 3: 100}
    aois = [_aoi() for _ in hues]
    order = _sort(aois, AOISortService.COLOR, target_hue=100, get_hue=lambda item: hues[item[0]])
    assert order == [3, 1, 0, 2]


def test_color_sort_without_target_leaves_order_unchanged():
    aois = [_aoi(area=3), _aoi(area=1)]
    assert _sort(aois, AOISortService.COLOR, target_hue=None, get_hue=lambda item: 0) == [0, 1]


def test_color_sort_target_hue_zero_is_a_real_target():
    """Hue 0 (red) must not be mistaken for 'no target'."""
    hues = {0: 180, 1: 5}
    aois = [_aoi() for _ in hues]
    assert _sort(aois, AOISortService.COLOR, target_hue=0, get_hue=lambda item: hues[item[0]]) == [1, 0]


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------

def test_unknown_method_fails_clearly():
    with pytest.raises(ValueError, match="Unknown AOI sort method: 'size'"):
        _sort([_aoi()], "size")


def test_color_sort_without_hue_getter_fails_clearly():
    with pytest.raises(ValueError, match="get_hue"):
        _sort([_aoi()], AOISortService.COLOR, target_hue=10)


def test_works_with_gallery_shaped_items():
    items = [(0, 0, _aoi(area=9)), (1, 0, _aoi(area=1)), (0, 1, _aoi(area=4))]
    result = AOISortService.sort(items, AOISortService.AREA_ASC, get_aoi=lambda item: item[2])
    assert [(image, index) for image, index, _ in result] == [(1, 0), (0, 1), (0, 0)]
