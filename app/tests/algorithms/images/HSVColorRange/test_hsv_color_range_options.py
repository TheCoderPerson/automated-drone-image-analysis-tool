"""Every format HSV Color Range options have been saved in reads back the way
the service runs it - including as the strings ADIAT_Data.xml returns."""

import cv2
import numpy as np
import pytest

from algorithms.images.HSVColorRange.services.HSVColorRangeOptions import (
    HSVOptionsError, normalize_hsv_ranges, parse_hsv_configs)
from algorithms.images.HSVColorRange.services.HSVColorRangeService import HSVColorRangeService
from helpers.ColorUtils import ColorUtils

_RANGES = {'h': 0.5, 's': 0.6, 'v': 0.8, 'h_minus': 0.05, 'h_plus': 0.04,
           's_minus': 0.1, 's_plus': 0.2, 'v_minus': 0.1, 'v_plus': 0.15}


def _xml(options):
    """Options as XmlService stores and reads them: str(value), '' when falsy."""
    return {k: (str(v) if v else '') for k, v in options.items()}


def _bounds(bounds):
    return [(lo.tolist(), hi.tolist()) for lo, hi in bounds]


def _service_bounds(options):
    service = HSVColorRangeService((0, 0, 0), 1, 0, 5, False, options)
    return [_bounds(spec['bounds']) for spec in service._specs]


# ---------------------------------------------------------------------------
# hsv_configs (current)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('to_xml', [False, True], ids=['dict', 'xml-strings'])
def test_hsv_configs_read_back_every_colour(to_xml):
    options = {'hsv_configs': [{'selected_color': (10, 20, 30), 'hsv_ranges': dict(_RANGES)},
                               {'selected_color': (200, 100, 50), 'hsv_ranges': dict(_RANGES, h=0.1)}]}
    configs = parse_hsv_configs(_xml(options) if to_xml else options)

    assert [c['selected_color'] for c in configs] == [(10, 20, 30), (200, 100, 50)]
    assert configs[0]['hsv_ranges'] == pytest.approx(_RANGES)
    assert configs[1]['hsv_ranges']['h'] == pytest.approx(0.1)


def test_hsv_configs_entries_as_strings():
    options = {'hsv_configs': [{'selected_color': '(1, 2, 3)', 'hsv_ranges': str(_RANGES)}]}
    (config,) = parse_hsv_configs(options)
    assert config['selected_color'] == (1, 2, 3)
    assert config['hsv_ranges'] == pytest.approx(_RANGES)


def test_hsv_configs_present_but_unusable_yields_nothing():
    """It wins over the older keys even then, as it always has in the service."""
    options = {'hsv_configs': [{'selected_color': (1, 2, 3)}], 'selected_color': (1, 2, 3)}
    assert parse_hsv_configs(options) == []


def test_ranges_without_a_centre_take_it_from_the_colour():
    offsets = {k: v for k, v in _RANGES.items() if k not in ('h', 's', 'v')}
    (config,) = parse_hsv_configs({'hsv_configs': [{'selected_color': (255, 0, 0), 'hsv_ranges': offsets}]})
    assert (config['hsv_ranges']['h'], config['hsv_ranges']['s'], config['hsv_ranges']['v']) == (0.0, 1.0, 1.0)


def test_ranges_without_a_colour_get_one_from_the_centre():
    (config,) = parse_hsv_configs({'hsv_configs': [{'hsv_ranges': dict(_RANGES, h=0.0, s=1.0, v=1.0)}]})
    assert config['selected_color'] == (255, 0, 0)


def test_qcolor_no_hue_is_read_as_zero():
    assert normalize_hsv_ranges(dict(_RANGES, h=-1.0))['h'] == 0.0


def test_unreadable_values_raise_a_clear_error():
    with pytest.raises(HSVOptionsError):
        parse_hsv_configs({'hsv_configs': "[{'selected_color': (1, 2"})
    with pytest.raises(HSVOptionsError):
        parse_hsv_configs({'hsv_configs': [{'selected_color': 'red', 'hsv_ranges': _RANGES}]})


def test_nothing_configured():
    assert parse_hsv_configs({}) == []
    assert parse_hsv_configs({'hsv_configs': '', 'selected_color': ''}) == []
    assert parse_hsv_configs(None) == []


# ---------------------------------------------------------------------------
# hsv_ranges (single colour)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('to_xml', [False, True], ids=['dict', 'xml-strings'])
def test_single_hsv_ranges(to_xml):
    options = {'hsv_ranges': dict(_RANGES), 'selected_color': (9, 8, 7)}
    (config,) = parse_hsv_configs(_xml(options) if to_xml else options)
    assert config['selected_color'] == (9, 8, 7)
    assert config['hsv_ranges'] == pytest.approx(_RANGES)


# ---------------------------------------------------------------------------
# hsv_window (absolute degrees and percent)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('window, expected', [
    ({'h_min': 170, 'h_max': 10, 's_min': 50, 's_max': 100, 'v_min': 40, 'v_max': 100},
     [([85, 127, 102], [179, 255, 255]), ([0, 127, 102], [5, 255, 255])]),
    ({'h_min': 100, 'h_max': 140, 's_min': 33, 's_max': 67, 'v_min': 25, 'v_max': 75},
     [([50, 84, 63], [70, 170, 191])]),
], ids=['wraps', 'no-wrap'])
def test_hsv_window_runs_with_its_original_bounds(window, expected):
    """The service computed these by truncation; an old window must still
    detect exactly what it did."""
    (config,) = parse_hsv_configs({'hsv_window': window})
    assert _bounds(config['bounds']) == expected
    assert _service_bounds({'hsv_window': window}) == [expected]
    assert _service_bounds(_xml({'hsv_window': window})) == [expected]


def test_hsv_window_centre_and_offsets_span_the_window():
    (config,) = parse_hsv_configs({'hsv_window': {'h_min': 350, 'h_max': 30, 's_min': 20, 's_max': 60,
                                                  'v_min': 40, 'v_max': 100}})
    r = config['hsv_ranges']
    assert r['h'] * 360 == pytest.approx(10.0)
    assert (r['h_minus'] * 360, r['h_plus'] * 360) == pytest.approx((20.0, 20.0))
    assert (r['s'] - r['s_minus'], r['s'] + r['s_plus']) == pytest.approx((0.2, 0.6))


# ---------------------------------------------------------------------------
# selected_color + thresholds (oldest; OpenCV units)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('rgb, thresholds', [
    ((100, 150, 200), (8, 20, 20)),
    ((255, 0, 0), (10, 30, 30)),       # wraps across 0
    ((0, 255, 0), (0, 0, 0)),          # zero thresholds: XML wrote them as ''
])
@pytest.mark.parametrize('to_xml', [False, True], ids=['ints', 'xml-strings'])
def test_legacy_thresholds_run_exactly_as_before(rgb, thresholds, to_xml):
    """Thresholds are OpenCV units round the colour - not percentages, which is
    how the controllers used to read them back."""
    options = {'selected_color': rgb, 'hue_threshold': thresholds[0],
               'saturation_threshold': thresholds[1], 'value_threshold': thresholds[2]}
    centre = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0][0]
    expected = _bounds(ColorUtils.get_hsv_color_range(centre, *thresholds))

    assert _service_bounds(_xml(options) if to_xml else options) == [expected]
    (config,) = parse_hsv_configs(_xml(options) if to_xml else options)
    assert _bounds(ColorUtils.hsv_ranges_to_bounds(config['hsv_ranges'])) == expected


def test_legacy_near_white_now_matches_every_hue():
    """The one deliberate change to how an old setting runs: a white, grey or
    black colour's hue window was centred on red (its undefined hue read as
    0), so it kept warm whites and dropped cool ones. Saturation and value
    bounds are unchanged."""
    rgb, thresholds = (240, 240, 240), (12, 40, 25)
    options = {'selected_color': rgb, 'hue_threshold': thresholds[0],
               'saturation_threshold': thresholds[1], 'value_threshold': thresholds[2]}
    centre = cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0][0]
    old_lo, old_hi = ColorUtils.get_hsv_color_range(centre, *thresholds)[0]

    (bounds,) = _service_bounds(options)

    assert bounds == [([0, int(old_lo[1]), int(old_lo[2])], [179, int(old_hi[1]), int(old_hi[2])])]


def test_legacy_thresholds_missing_use_the_service_defaults():
    centre = cv2.cvtColor(np.uint8([[(100, 150, 200)]]), cv2.COLOR_RGB2HSV)[0][0]
    expected = _bounds(ColorUtils.get_hsv_color_range(centre, 10, 30, 30))
    assert _service_bounds({'selected_color': (100, 150, 200)}) == [expected]
