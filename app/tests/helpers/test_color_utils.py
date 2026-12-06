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


def test_default_identifier_color_is_magenta():
    from helpers.ColorUtils import DEFAULT_IDENTIFIER_COLOR

    assert DEFAULT_IDENTIFIER_COLOR == (255, 0, 255)


def test_no_surface_hard_codes_its_own_identifier_colour_fallback():
    """A result file without the colour must look the same everywhere.

    The fallback used to be black in XmlService, yellow in the exports and
    magenta in the highlight service, each written where it was needed. Every
    reader of settings['identifier_color'] now falls back to
    DEFAULT_IDENTIFIER_COLOR; a literal tuple there is the old drift returning.
    """
    import os
    import re

    app_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    literal_fallback = re.compile(r"""get\(\s*['"]identifier_color['"]\s*\)?\s*,\s*\(""")
    offenders = []
    for folder, _, files in os.walk(app_root):
        if os.sep + 'tests' in folder:
            continue
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding='utf-8', errors='replace') as handle:
                for number, line in enumerate(handle, 1):
                    if literal_fallback.search(line):
                        offenders.append(f"{os.path.relpath(path, app_root)}:{number}")

    assert offenders == []


# --------------------------------------------------------------------------- #
#  normalize_rgb / rgb_to_setting: one reader and one writer for a colour     #
#  kept in preferences. The main window saved a tuple and the wizard read     #
#  only "r,g,b", so a colour chosen in one was silently ignored by the other. #
# --------------------------------------------------------------------------- #

class _FakeQColor:
    """Stands in for QColor so this helper test needs no QApplication."""

    def __init__(self, r, g, b):
        self._rgb = (r, g, b)

    def red(self):
        return self._rgb[0]

    def green(self):
        return self._rgb[1]

    def blue(self):
        return self._rgb[2]


@pytest.mark.parametrize('stored', [
    (0, 85, 255),                 # the main window's tuple
    [0, 85, 255],                 # a tuple handed back as a list
    ['0', '85', '255'],           # ...or as a list of strings (INI-backed QSettings)
    '0,85,255',                   # the wizard's string
    '0, 85, 255',
    '(0, 85, 255)',
    '[0, 85, 255]',
    (0, 85, 255, 128),            # an alpha channel is ignored
    (0.0, 85.0, 255.0),
    _FakeQColor(0, 85, 255),
])
def test_normalize_rgb_reads_every_stored_form(stored):
    assert ColorUtils.normalize_rgb(stored) == (0, 85, 255)


@pytest.mark.parametrize('not_a_color', [
    None, '', 'red', '1,2', '1,2,3,4', (1, 2), '256,0,0', (-1, 0, 0), 'a,b,c', 12, True, {'r': 1},
])
def test_normalize_rgb_rejects_what_is_not_a_color(not_a_color):
    assert ColorUtils.normalize_rgb(not_a_color) is None


def test_black_is_a_color_not_a_missing_value():
    assert ColorUtils.normalize_rgb((0, 0, 0)) == (0, 0, 0)
    assert ColorUtils.rgb_to_setting((0, 0, 0)) == '0,0,0'


@pytest.mark.parametrize('color', [(0, 85, 255), [0, 85, 255], '(0, 85, 255)', _FakeQColor(0, 85, 255)])
def test_rgb_to_setting_writes_the_one_form_every_build_reads(color):
    stored = ColorUtils.rgb_to_setting(color)

    assert stored == '0,85,255'
    assert ColorUtils.normalize_rgb(stored) == (0, 85, 255)


def test_rgb_to_setting_of_a_non_color_is_none():
    assert ColorUtils.rgb_to_setting('red') is None
