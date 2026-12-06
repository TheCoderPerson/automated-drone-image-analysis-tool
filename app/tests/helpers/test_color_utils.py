import pytest
import numpy as np
from helpers.ColorUtils import ColorUtils


def test_get_rgb_color_range_normal_case():
    """Test RGB color range calculation with normal values."""
    base_color = (100, 150, 200)
    r_range, g_range, b_range = 10, 20, 30
    expected_min = (90, 130, 170)
    expected_max = (110, 170, 230)

    result_min, result_max = ColorUtils.get_rgb_color_range(base_color, r_range, g_range, b_range)

    assert result_min == expected_min
    assert result_max == expected_max


def test_get_rgb_color_range_exceed_max():
    """Test RGB color range when values exceed 255."""
    base_color = (250, 240, 230)
    r_range, g_range, b_range = 10, 20, 30
    expected_min = (240, 220, 200)
    expected_max = (255, 255, 255)

    result_min, result_max = ColorUtils.get_rgb_color_range(base_color, r_range, g_range, b_range)

    assert result_min == expected_min
    assert result_max == expected_max


def test_get_rgb_color_range_below_min():
    """Test RGB color range when values go below 0."""
    base_color = (10, 20, 30)
    r_range, g_range, b_range = 15, 25, 35
    expected_min = (0, 0, 0)
    expected_max = (25, 45, 65)

    result_min, result_max = ColorUtils.get_rgb_color_range(base_color, r_range, g_range, b_range)

    assert result_min == expected_min
    assert result_max == expected_max


def test_get_rgb_color_range_exact_bounds():
    """Test RGB color range with zero range."""
    base_color = (0, 0, 0)
    r_range, g_range, b_range = 0, 0, 0
    expected_min = (0, 0, 0)
    expected_max = (0, 0, 0)

    result_min, result_max = ColorUtils.get_rgb_color_range(base_color, r_range, g_range, b_range)

    assert result_min == expected_min
    assert result_max == expected_max


def test_get_rgb_color_range_upper_bounds():
    """Test RGB color range at maximum values."""
    base_color = (255, 255, 255)
    r_range, g_range, b_range = 0, 0, 0
    expected_min = (255, 255, 255)
    expected_max = (255, 255, 255)

    result_min, result_max = ColorUtils.get_rgb_color_range(base_color, r_range, g_range, b_range)

    assert result_min == expected_min
    assert result_max == expected_max


def test_get_hsv_color_range_normal_case():
    """Test HSV color range calculation with normal values (no wraparound)."""
    hsv = (90, 128, 200)  # H=90, S=128, V=200
    h_range, s_range, v_range = 10, 20, 30

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)

    assert len(result) == 1  # No wraparound, single range
    lower, upper = result[0]
    assert lower[0] == 80  # H - h_range
    assert upper[0] == 100  # H + h_range
    assert lower[1] == 108  # S - s_range
    assert upper[1] == 148  # S + s_range
    assert lower[2] == 170  # V - v_range
    assert upper[2] == 230  # V + v_range


def test_get_hsv_color_range_lower_wraparound():
    """Test HSV color range with lower hue wraparound (e.g., H=5, range=10)."""
    hsv = (5, 128, 200)
    h_range, s_range, v_range = 10, 20, 30

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)

    assert len(result) == 2  # Wraparound, two ranges
    # First range: [175, 179] (wraparound at lower bound)
    # Second range: [0, 15] (normal range)
    lower1, upper1 = result[0]
    lower2, upper2 = result[1]

    assert lower1[0] == 175  # 180 + (5 - 10) = 175
    assert upper1[0] == 179
    assert lower2[0] == 0
    assert upper2[0] == 15  # 5 + 10 = 15


def test_get_hsv_color_range_upper_wraparound():
    """Test HSV color range with upper hue wraparound (e.g., H=175, range=10)."""
    hsv = (175, 128, 200)
    h_range, s_range, v_range = 10, 20, 30

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)

    assert len(result) == 2  # Wraparound, two ranges
    lower1, upper1 = result[0]
    lower2, upper2 = result[1]

    assert lower1[0] == 165  # 175 - 10 = 165
    assert upper1[0] == 179
    assert lower2[0] == 0
    assert upper2[0] == 5  # (175 + 10) - 180 = 5


def test_get_hsv_color_range_large_hue_range():
    """Test HSV color range with very large hue range (select all hues)."""
    hsv = (90, 128, 200)
    h_range, s_range, v_range = 90, 20, 30  # h_range >= 90 selects all

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)

    assert len(result) == 1
    lower, upper = result[0]
    assert lower[0] == 0
    assert upper[0] == 179  # Full hue range


def test_get_hsv_color_range_saturation_bounds():
    """Test HSV color range saturation bounds clamping."""
    hsv = (90, 10, 200)
    h_range, s_range, v_range = 5, 20, 30

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)
    lower, upper = result[0]

    assert lower[1] == 0  # Clamped to 0
    assert upper[1] == 30  # 10 + 20 = 30


def test_get_hsv_color_range_value_bounds():
    """Test HSV color range value bounds clamping."""
    hsv = (90, 128, 250)
    h_range, s_range, v_range = 5, 20, 30

    result = ColorUtils.get_hsv_color_range(hsv, h_range, s_range, v_range)
    lower, upper = result[0]

    assert lower[2] == 220  # 250 - 30 = 220
    assert upper[2] == 255  # Clamped to 255


def test_parse_rgb_string_with_parentheses():
    """Test parsing RGB string with parentheses."""
    rgb_str = "(100, 150, 200)"
    result = ColorUtils.parse_rgb_string(rgb_str)

    assert result == (100, 150, 200)


def test_parse_rgb_string_with_brackets():
    """Test parsing RGB string with brackets."""
    rgb_str = "[100, 150, 200]"
    result = ColorUtils.parse_rgb_string(rgb_str)

    assert result == (100, 150, 200)


def test_parse_rgb_string_with_braces():
    """Test parsing RGB string with braces."""
    rgb_str = "{100, 150, 200}"
    result = ColorUtils.parse_rgb_string(rgb_str)

    assert result == (100, 150, 200)


def test_parse_rgb_string_no_brackets():
    """Test parsing RGB string without brackets."""
    rgb_str = "100, 150, 200"
    result = ColorUtils.parse_rgb_string(rgb_str)

    assert result == (100, 150, 200)


def test_parse_rgb_string_invalid():
    """Test parsing invalid RGB string."""
    invalid_strings = [
        "not a color",
        "100, 150",  # Only 2 values
        "100, 150, 200, 250",  # Too many values
        "",
        "abc, def, ghi"
    ]

    for invalid_str in invalid_strings:
        result = ColorUtils.parse_rgb_string(invalid_str)
        assert result is None


def test_parse_rgb_string_non_string():
    """Test parsing non-string input."""
    result = ColorUtils.parse_rgb_string(123)
    assert result is None

    result = ColorUtils.parse_rgb_string(None)
    assert result is None


# ---------------------------------------------------------------------------
# Fractional HSV convention: hue as a fraction of the full circle, x180 for
# OpenCV units, rounded to the nearest unit.
# ---------------------------------------------------------------------------

def _hue_strip():
    """HSV image holding every OpenCV hue once, fully saturated and bright."""
    strip = np.zeros((1, 180, 3), dtype=np.uint8)
    strip[0, :, 0] = np.arange(180)
    strip[0, :, 1:] = 200
    return strip


def _matched_hues(hsv_ranges):
    mask = ColorUtils.hsv_mask_from_fraction_ranges(_hue_strip(), hsv_ranges)
    return [int(h) for h in np.nonzero(mask[0])[0]]


def _ranges(h, h_minus, h_plus, s=200 / 255, v=200 / 255, sv_width=0.1):
    return {'h': h, 's': s, 'v': v, 'h_minus': h_minus, 'h_plus': h_plus,
            's_minus': sv_width, 's_plus': sv_width, 'v_minus': sv_width, 'v_plus': sv_width}


@pytest.mark.parametrize("degrees, expected", [
    (0, 0), (2, 1), (120, 60), (240, 120), (280, 140), (358, 179),
    (359, 0),   # 179.5 units rounds up and wraps to 0
    (360, 0),
])
def test_hue_fraction_to_cv_uses_180_units_and_rounds(degrees, expected):
    assert ColorUtils.hue_fraction_to_cv(degrees / 360) == expected


@pytest.mark.parametrize("bad_hue", [-1.0, -0.5, None, "red", float("nan"), float("inf")])
def test_hue_fraction_to_cv_maps_unusable_hue_to_zero(bad_hue):
    # Qt reports hue -1 for white, grey and black
    assert ColorUtils.hue_fraction_to_cv(bad_hue) == 0


@pytest.mark.parametrize("units", [0, 1, 2, 5, 10, 15, 20, 35, 90])
def test_hue_width_round_trips_through_fraction(units):
    assert ColorUtils.hue_width_fraction_to_cv(ColorUtils.cv_hue_to_fraction(units)) == units


def test_hue_width_given_in_degrees_is_not_truncated():
    # +/-2 degrees is one OpenCV unit; truncation used to turn it into zero
    assert ColorUtils.hue_width_fraction_to_cv(2 / 360) == 1
    assert ColorUtils.hue_width_fraction_to_cv(20 / 360) == 10
    assert ColorUtils.hue_width_fraction_to_cv(-0.2) == 0


@pytest.mark.parametrize("fraction, expected", [(0.0, 0), (0.5, 128), (1.0, 255), (-0.3, 0), (1.7, 255), (75 / 255, 75)])
def test_unit_fraction_to_u8_rounds_and_clamps(fraction, expected):
    assert ColorUtils.unit_fraction_to_u8(fraction) == expected


def test_fraction_ranges_match_the_requested_hue_window():
    # 280 degrees +/-20 degrees is OpenCV hues 130-150
    assert _matched_hues(_ranges(280 / 360, 20 / 360, 20 / 360)) == list(range(130, 151))


def test_fraction_ranges_wrap_below_zero():
    # Red: 0 degrees +/-20 degrees covers 170-179 and 0-10
    assert _matched_hues(_ranges(0.0, 20 / 360, 20 / 360)) == list(range(0, 11)) + list(range(170, 180))


def test_fraction_ranges_wrap_above_179():
    assert _matched_hues(_ranges(350 / 360, 10 / 360, 30 / 360)) == list(range(0, 11)) + list(range(170, 180))


@pytest.mark.parametrize("h_minus, h_plus", [(0.5, 0.5), (0.7, 0.7), (1.0, 0.0), (90 / 180, 89 / 180)])
def test_fraction_ranges_covering_the_circle_match_every_hue(h_minus, h_plus):
    assert _matched_hues(_ranges(0.25, h_minus, h_plus)) == list(range(180))


def test_fraction_ranges_just_short_of_the_circle_leave_a_gap():
    matched = _matched_hues(_ranges(0.5, 89 / 180, 89 / 180))
    assert len(matched) == 179
    assert 0 not in matched


def test_fraction_ranges_with_invalid_hue_do_not_raise():
    # White saved by the settings screens with Qt's hue of -1
    ranges = _ranges(-1.0, 20 / 180, 20 / 180, s=0.0, v=1.0, sv_width=0.5)
    bounds = ColorUtils.hsv_fraction_ranges_to_cv_bounds(ranges)
    for lower, upper in bounds:
        assert lower.dtype == np.uint8 and upper.dtype == np.uint8
    white = np.array([[[0, 0, 255]]], dtype=np.uint8)
    assert ColorUtils.hsv_mask_from_fraction_ranges(white, ranges)[0, 0] == 255


def test_fraction_ranges_clamp_saturation_and_value():
    window = ColorUtils.hsv_fraction_ranges_to_cv_window(_ranges(0.5, 0.1, 0.1, s=0.9, v=0.1, sv_width=0.5))
    assert (window['s_low'], window['s_high']) == (102, 255)
    assert (window['v_low'], window['v_high']) == (0, 154)


def test_fraction_ranges_missing_widths_count_as_zero():
    window = ColorUtils.hsv_fraction_ranges_to_cv_window({'h': 0.5, 's': 0.5, 'v': 0.5})
    assert window['center'] == (90, 128, 128)
    assert (window['h_minus'], window['h_plus']) == (0, 0)
    assert (window['s_low'], window['s_high'], window['v_low'], window['v_high']) == (128, 128, 128, 128)


def test_fraction_ranges_without_centre_colour_raise_clear_error():
    with pytest.raises(ValueError, match="missing its centre colour"):
        ColorUtils.hsv_fraction_ranges_to_cv_window({'h_minus': 0.1, 'h_plus': 0.1})


@pytest.mark.parametrize("center, minus, plus, expected", [
    (90, 10, 10, [(80, 100)]),
    (5, 10, 10, [(175, 179), (0, 15)]),
    (175, 10, 10, [(165, 179), (0, 5)]),
    (0, 0, 0, [(0, 0)]),
    (60, 90, 89, [(0, 179)]),
    (60, 200, 200, [(0, 179)]),
])
def test_hue_span_to_cv_segments(center, minus, plus, expected):
    assert ColorUtils.hue_span_to_cv_segments(center, minus, plus) == expected


def test_circular_hue_stats_for_ordinary_samples():
    mean, minus, plus = ColorUtils.circular_hue_stats([14, 16, 19])
    assert mean == pytest.approx(16.333, abs=0.01)
    assert mean - minus == pytest.approx(14, abs=1e-6)
    assert mean + plus == pytest.approx(19, abs=1e-6)


def test_circular_hue_stats_for_red_samples_either_side_of_zero():
    # A plain average of these is 90 (cyan); the circular mean is 0 (red)
    mean, minus, plus = ColorUtils.circular_hue_stats([178, 179, 0, 1, 2])
    assert min(mean, 180 - mean) == pytest.approx(0, abs=1e-6)
    assert minus == pytest.approx(2, abs=1e-6)
    assert plus == pytest.approx(2, abs=1e-6)


def test_circular_hue_stats_empty_and_evenly_spread():
    assert ColorUtils.circular_hue_stats([]) is None
    mean, minus, plus = ColorUtils.circular_hue_stats([0, 45, 90, 135])
    assert minus + plus >= 135


def test_hue_samples_to_cv_segments_covers_samples_plus_tolerance():
    assert ColorUtils.hue_samples_to_cv_segments([14, 16, 19]) == [(14, 19)]
    assert ColorUtils.hue_samples_to_cv_segments([14, 16, 19], tolerance=3) == [(11, 22)]
    assert ColorUtils.hue_samples_to_cv_segments([]) == []


def test_hue_samples_to_cv_segments_keeps_red_narrow():
    # Clamping these to 0-179 used to give 0-179: every hue in the image
    assert ColorUtils.hue_samples_to_cv_segments([178, 2], tolerance=1) == [(177, 179), (0, 3)]
