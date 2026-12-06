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
# Hue: stored fractions of 360 degrees -> OpenCV units (0-179, 2 degrees each)
# ---------------------------------------------------------------------------

def test_hue_fraction_maps_typed_degrees_exactly():
    """A full turn is 180 OpenCV units; scaling by 179 and truncating moved
    a typed 200 degrees to 202 and 20 degrees to 18."""
    assert ColorUtils.hue_fraction_to_opencv(200 / 360) == 100
    assert ColorUtils.hue_fraction_to_opencv(20 / 360) == 10
    assert ColorUtils.hue_fraction_to_opencv(-160 / 360) == -80


@pytest.mark.parametrize('units', [5, 10, 15, 20, 35, 89])
def test_hue_fraction_reads_offsets_stored_as_units_over_179(units):
    """Presets and saved settings store offsets as units / 179; they must read
    back as the same number of units."""
    assert ColorUtils.hue_fraction_to_opencv(units / 179) == units


@pytest.mark.parametrize('low, high, expected', [
    (-80, 10, [(100, 179), (0, 10)]),     # wraps below 0
    (150, 190, [(150, 179), (0, 10)]),    # wraps past 179
    (50, 70, [(50, 70)]),                 # no wrap
    (-90, 90, [(0, 179)]),                # a full turn is every hue
    (-200, -150, [(160, 179), (0, 30)]),  # more than a turn below 0
], ids=['below-0', 'past-179', 'no-wrap', 'full-turn', 'far-below-0'])
def test_opencv_hue_spans(low, high, expected):
    assert ColorUtils.opencv_hue_spans(low, high) == expected


def test_hsv_ranges_to_bounds_for_a_range_typed_across_zero():
    """The HSV row's 'H 200-20, S 43-100, V 25-100' around pure red."""
    hsv_ranges = {'h': 0.0, 's': 1.0, 'v': 1.0,
                  'h_minus': 160 / 360, 'h_plus': 20 / 360,
                  's_minus': 0.57, 's_plus': 0.0, 'v_minus': 0.75, 'v_plus': 0.0}

    bounds = ColorUtils.hsv_ranges_to_bounds(hsv_ranges)

    assert [(int(lo[0]), int(hi[0])) for lo, hi in bounds] == [(100, 179), (0, 10)]
    assert all(lo[1] == 110 and hi[1] == 255 and lo[2] == 64 and hi[2] == 255 for lo, hi in bounds)


# ---------------------------------------------------------------------------
# Saturation / value bounds land on the value asked for
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('fraction, expected', [
    (1.0, 255), (0.0, 0), (1.3, 255), (-0.2, 0),
    (0.5, 128),           # 127.5 rounds up
    (200 / 255, 200),
])
def test_fraction_to_u8(fraction, expected):
    assert ColorUtils.fraction_to_u8(fraction) == expected


@pytest.mark.parametrize('s, s_plus', [
    (150.6 / 255, 104.4 / 255),   # centre and offset both fractional
    (0.626, 0.374),
    (0.9, 0.1),
    (0.333, 0.667),
])
def test_an_upper_bound_of_100_percent_is_full_scale(s, s_plus):
    """Truncating the centre and the offset separately left a typed 100% at
    253 or 254, dropping fully saturated and fully bright pixels."""
    bounds = ColorUtils.hsv_ranges_to_bounds({'h': 0.3, 's': s, 'v': s, 'h_minus': 0.05, 'h_plus': 0.05,
                                              's_minus': 0.1, 's_plus': s_plus, 'v_minus': 0.1, 'v_plus': s_plus})
    assert int(bounds[0][1][1]) == 255
    assert int(bounds[0][1][2]) == 255


def test_bounds_for_qcolor_no_hue_read_as_red():
    """QColor reports -1 for a grey's hue; the bounds read it as 0."""
    ranges = {'h': -1.0, 's': 0.5, 'v': 0.5, 'h_minus': 5 / 180, 'h_plus': 5 / 180,
              's_minus': 0.1, 's_plus': 0.1, 'v_minus': 0.1, 'v_plus': 0.1}
    assert [(int(lo[0]), int(hi[0])) for lo, hi in ColorUtils.hsv_ranges_to_bounds(ranges)] == [(175, 179), (0, 5)]


# ---------------------------------------------------------------------------
# White, grey and black
# ---------------------------------------------------------------------------

_GREY = {'h': 0.0, 's': 0.03, 'v': 0.8, 'h_minus': 10 / 180, 'h_plus': 10 / 180,
         's_minus': 0.03, 's_plus': 0.1, 'v_minus': 0.2, 'v_plus': 0.1}


@pytest.mark.parametrize('saturation, expected', [(0.0, True), (0.099, True), (0.1, False), (0.8, False), ('x', False)])
def test_is_achromatic(saturation, expected):
    assert ColorUtils.is_achromatic(saturation) is expected


def test_achromatic_target_accepts_every_hue_when_asked():
    bounds = ColorUtils.hsv_ranges_to_bounds(_GREY, ignore_hue_when_achromatic=True)
    assert [(int(lo[0]), int(hi[0])) for lo, hi in bounds] == [(0, 179)]
    assert (int(bounds[0][0][1]), int(bounds[0][1][1])) == (0, 33)


def test_achromatic_handling_is_opt_in():
    """Streaming Color Detection shares this function and keeps its hue window."""
    bounds = ColorUtils.hsv_ranges_to_bounds(_GREY)
    assert [(int(lo[0]), int(hi[0])) for lo, hi in bounds] == [(170, 179), (0, 10)]


def test_chromatic_target_keeps_its_hue_window_with_the_flag():
    ranges = dict(_GREY, s=0.5)
    bounds = ColorUtils.hsv_ranges_to_bounds(ranges, ignore_hue_when_achromatic=True)
    assert [(int(lo[0]), int(hi[0])) for lo, hi in bounds] == [(170, 179), (0, 10)]


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def test_default_offsets_are_the_wizard_moderate_preset():
    offsets = ColorUtils.default_hsv_offsets()
    assert ColorUtils.hue_fraction_to_opencv(offsets['h_minus']) == 15
    assert ColorUtils.hue_fraction_to_opencv(offsets['h_plus']) == 15
    assert round(offsets['s_minus'] * 255) == round(offsets['v_plus'] * 255) == 75
    # Inside the 60 degree total the HSV picker flags as too wide
    assert (offsets['h_minus'] + offsets['h_plus']) * 360 <= 60


# ---------------------------------------------------------------------------
# Hue measured round the circle
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('hues, expected', [
    ([174, 175, 179, 0, 3, 5], (174, 11)),   # red, either side of 0
    ([30, 40, 35], (30, 10)),
    ([90], (90, 0)),
    ([0, 179], (179, 1)),
])
def test_opencv_hue_arc(hues, expected):
    assert ColorUtils.opencv_hue_arc(hues) == expected


def test_opencv_hue_arc_empty():
    assert ColorUtils.opencv_hue_arc([]) is None
    assert ColorUtils.opencv_hue_spread([]) is None


def test_opencv_hue_spread_centres_red_on_red():
    """A plain mean of red hues (175-179 and 0-5) lands on cyan, 90."""
    centre, minus, plus = ColorUtils.opencv_hue_spread(np.array([176, 178, 0, 2], dtype=np.uint8))
    assert centre == pytest.approx(179.0)
    assert (minus, plus) == pytest.approx((3.0, 3.0))
