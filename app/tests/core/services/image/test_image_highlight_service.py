"""
Comprehensive tests for ImageHighlightService.

Tests image highlighting and augmentation functionality.
"""

import pytest
import numpy as np
from unittest.mock import patch, MagicMock
from core.services.image.ImageHighlightService import (
    ImageHighlightService,
    DEFAULT_PIXEL_HIGHLIGHT_OPACITY,
    PIXEL_HIGHLIGHT_COLOR_SETTING,
    PIXEL_HIGHLIGHT_OPACITY_SETTING,
    get_pixel_highlight_color,
    get_pixel_highlight_opacity,
    normalize_pixel_highlight_opacity,
    resolve_pixel_highlight,
    set_pixel_highlight_color,
    set_pixel_highlight_opacity,
)
from helpers.ColorUtils import DEFAULT_IDENTIFIER_COLOR


@pytest.fixture
def image_highlight_service():
    """Fixture providing an ImageHighlightService instance."""
    return ImageHighlightService()


@pytest.fixture
def test_image():
    """Create a test image."""
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    img[50:150, 50:150] = [255, 255, 255]  # White square
    return img


def test_image_highlight_service_initialization(image_highlight_service):
    """Test ImageHighlightService initialization."""
    assert image_highlight_service is not None


def test_highlight_aois(image_highlight_service, test_image):
    """Test highlighting AOIs on an image."""
    aois = [
        {
            'center': (100, 100),
            'radius': 20,
            'area': 400
        }
    ]

    highlighted = ImageHighlightService.highlight_aoi_pixels(
        test_image,
        aois,
        highlight_color=(255, 0, 0)
    )

    assert highlighted.shape == test_image.shape
    assert highlighted.dtype == test_image.dtype


def test_apply_visibility_mask_hides_pixels_outside_range(test_image):
    """Visibility masks should black out pixels that are not visible."""
    visible_mask = np.zeros((200, 200), dtype=bool)
    visible_mask[75:125, 75:125] = True

    masked = ImageHighlightService.apply_visibility_mask(test_image, visible_mask)

    assert np.all(masked[0, 0] == 0)
    assert np.all(masked[100, 100] == test_image[100, 100])


def test_apply_boolean_mask_highlight_blends_highlight_color(test_image):
    """Boolean mask highlighting should tint only the selected pixels."""
    highlight_mask = np.zeros((200, 200), dtype=bool)
    highlight_mask[100, 100] = True

    highlighted = ImageHighlightService.apply_boolean_mask_highlight(
        test_image,
        highlight_mask,
        highlight_color=(0, 255, 255),
        alpha=0.5
    )

    assert np.array_equal(highlighted[0, 0], test_image[0, 0])
    assert not np.array_equal(highlighted[100, 100], test_image[100, 100])


@pytest.mark.parametrize('identifier_color', [(255, 0, 0), (0, 0, 255)])
def test_apply_mask_highlight_tints_in_the_identifier_colour(tmp_path, identifier_color):
    """The viewer passes an RGB image, so a red identifier must tint the
    detected pixels red, not blue (regression: the colour was swapped to BGR)."""
    import cv2

    image = np.zeros((10, 10, 3), dtype=np.uint8)
    mask = np.zeros((10, 10), dtype=np.uint8)
    mask[5, 5] = 255
    mask_path = str(tmp_path / 'mask.png')
    cv2.imwrite(mask_path, mask)

    highlighted = ImageHighlightService.apply_mask_highlight(image, mask_path, identifier_color)

    expected = tuple(int(channel * 0.7) for channel in identifier_color)
    assert tuple(highlighted[5, 5]) == expected
    assert tuple(highlighted[0, 0]) == (0, 0, 0)


# --------------------------------------------------------------------------- #
#  read_mask: the mask drives an optional overlay, so a mask that is missing  #
#  or damaged must degrade to "no overlay", never to an exception. It used to #
#  raise out of the viewer's image load and take the photo down with it.      #
# --------------------------------------------------------------------------- #

def _write_mask_tiff(path, bands):
    """A mask TIFF shaped the way AlgorithmService.store_mask writes it."""
    import tifffile
    tifffile.imwrite(str(path), bands)
    return str(path)


def test_read_mask_returns_the_mask_band_of_a_single_band_tiff(tmp_path):
    mask = np.zeros((6, 8), dtype=np.uint8)
    mask[2, 3] = 255
    mask_path = _write_mask_tiff(tmp_path / 'mask.tif', mask)

    result = ImageHighlightService.read_mask(mask_path)

    assert result.dtype == np.uint8
    assert result.shape == (6, 8)
    assert np.array_equal(result, mask)


def test_read_mask_takes_band_zero_of_a_thermal_multi_band_tiff(tmp_path):
    """Thermal results append float32 temperature bands after the mask band."""
    mask = np.zeros((6, 8), dtype=np.float32)
    mask[1, 1] = 255.0
    temperatures = np.full((6, 8), 21.5, dtype=np.float32)
    mask_path = _write_mask_tiff(tmp_path / 'thermal.tif', np.stack([mask, temperatures]))

    result = ImageHighlightService.read_mask(mask_path)

    assert result.dtype == np.uint8
    assert result.shape == (6, 8)
    assert result[1, 1] == 255
    assert int(result.sum()) == 255, "only the mask band may be read, never the temperatures"


@pytest.mark.parametrize('mask_path', ['', None])
def test_read_mask_without_a_path_is_none(mask_path):
    assert ImageHighlightService.read_mask(mask_path) is None


def test_read_mask_of_a_missing_file_is_none_and_logged(tmp_path):
    missing = str(tmp_path / 'gone.tif')

    with patch('core.services.image.ImageHighlightService.LoggerService') as logger:
        assert ImageHighlightService.read_mask(missing) is None

    logger.return_value.warning.assert_called_once()
    assert missing in logger.return_value.warning.call_args.args[0]


@pytest.mark.parametrize('name, content', [
    ('truncated.tif', None),                    # a real mask cut short mid-copy
    ('garbage.tif', b'this is not a tiff at all'),
    ('empty.tif', b''),
    ('garbage.png', b'this is not a png either'),
])
def test_read_mask_of_a_damaged_file_is_none_and_logged(tmp_path, name, content):
    mask_path = tmp_path / name
    if content is None:
        whole = tmp_path / 'whole.tif'
        _write_mask_tiff(whole, np.full((64, 64), 255, dtype=np.uint8))
        content = whole.read_bytes()[:40]
    mask_path.write_bytes(content)

    with patch('core.services.image.ImageHighlightService.LoggerService') as logger:
        assert ImageHighlightService.read_mask(str(mask_path)) is None

    logger.return_value.warning.assert_called_once()
    assert str(mask_path) in logger.return_value.warning.call_args.args[0]


@pytest.mark.parametrize('damage', ['missing', 'garbage'])
def test_apply_mask_highlight_returns_the_image_untouched_without_a_usable_mask(tmp_path, test_image, damage):
    mask_path = tmp_path / 'mask.tif'
    if damage == 'garbage':
        mask_path.write_bytes(b'not a tiff')

    result = ImageHighlightService.apply_mask_highlight(test_image, str(mask_path), (255, 0, 0))

    assert np.array_equal(result, test_image)


def test_apply_mask_highlight_uses_a_mask_it_is_handed_instead_of_the_file(tmp_path, test_image):
    """The viewer reads the mask once per image and hands it back in, so the
    file must not be opened again."""
    mask = np.zeros((200, 200), dtype=np.uint8)
    mask[10, 20] = 255

    with patch('core.services.image.ImageHighlightService.tifffile.imread') as imread:
        result = ImageHighlightService.apply_mask_highlight(
            test_image, str(tmp_path / 'never_read.tif'), (255, 0, 0), mask=mask)

    imread.assert_not_called()
    assert tuple(result[10, 20]) == (178, 0, 0)
    assert np.array_equal(result[0, 0], test_image[0, 0])


def test_mask_highlight_defaults_to_the_shared_identifier_colour(test_image):
    from helpers.ColorUtils import DEFAULT_IDENTIFIER_COLOR

    mask = np.zeros((200, 200), dtype=np.uint8)
    mask[0, 0] = 255

    result = ImageHighlightService.apply_mask_highlight(test_image, '', mask=mask)

    assert DEFAULT_IDENTIFIER_COLOR == (255, 0, 255)
    assert tuple(result[0, 0]) == (178, 0, 178)


# ---------------------------------------------------------------------------
# Highlight colour and opacity: the reviewer's preference
# ---------------------------------------------------------------------------

class _Settings:
    """A SettingsService stand-in holding plain values."""

    def __init__(self, **values):
        self.values = dict(values)

    def get_setting(self, name, default_value=None):
        value = self.values.get(name)
        return value if value is not None else default_value

    def set_setting(self, name, value):
        self.values[name] = value


def test_the_default_opacity_is_the_strength_the_overlay_always_had():
    """Nothing stored must draw exactly what was drawn before the setting existed."""
    assert DEFAULT_PIXEL_HIGHLIGHT_OPACITY == 70


@pytest.mark.parametrize('stored, expected', [
    (70, 70),
    ('45', 45),          # QSettings hands numbers back as strings on some platforms
    (45.4, 45),
    ('62.6', 63),
    (10, 10),
    (100, 100),
    (5, 10),             # too faint to tell from the photo
    (0, 10),
    (-20, 10),
    (250, 100),
    (None, 70),
    ('', 70),
    ('abc', 70),
    (float('nan'), 70),
    (float('inf'), 70),
    ([50], 70),
])
def test_normalize_pixel_highlight_opacity(stored, expected):
    assert normalize_pixel_highlight_opacity(stored) == expected


def test_opacity_without_a_settings_service_is_the_default():
    assert get_pixel_highlight_opacity(None) == 70


def test_opacity_is_read_from_the_stored_preference():
    assert get_pixel_highlight_opacity(_Settings(**{PIXEL_HIGHLIGHT_OPACITY_SETTING: '35'})) == 35


def test_opacity_never_stored_is_the_default():
    assert get_pixel_highlight_opacity(_Settings()) == 70


def test_set_opacity_stores_a_whole_percentage_within_bounds():
    settings = _Settings()

    assert set_pixel_highlight_opacity(settings, 3) == 10
    assert settings.values[PIXEL_HIGHLIGHT_OPACITY_SETTING] == 10
    assert set_pixel_highlight_opacity(settings, 55) == 55
    assert settings.values[PIXEL_HIGHLIGHT_OPACITY_SETTING] == 55


@pytest.mark.parametrize('stored', [None, '', 'not a colour', '300,0,0', '1,2', (1, 2), 12])
def test_no_usable_stored_colour_means_follow_the_analysis_colour(stored):
    assert get_pixel_highlight_color(_Settings(**{PIXEL_HIGHLIGHT_COLOR_SETTING: stored})) is None


def test_colour_without_a_settings_service_is_none():
    assert get_pixel_highlight_color(None) is None


@pytest.mark.parametrize('stored', ['255,255,0', '(255, 255, 0)', (255, 255, 0), [255, 255, 0], ['255', '255', '0']])
def test_stored_colour_is_read_in_every_form_a_colour_has_been_saved_in(stored):
    assert get_pixel_highlight_color(_Settings(**{PIXEL_HIGHLIGHT_COLOR_SETTING: stored})) == (255, 255, 0)


def test_set_colour_stores_the_shared_r_g_b_spelling_and_reads_back():
    settings = _Settings()

    assert set_pixel_highlight_color(settings, (0, 128, 255)) == (0, 128, 255)

    assert settings.values[PIXEL_HIGHLIGHT_COLOR_SETTING] == '0,128,255'
    assert get_pixel_highlight_color(settings) == (0, 128, 255)


def test_clearing_the_colour_goes_back_to_the_analysis_colour():
    settings = _Settings(**{PIXEL_HIGHLIGHT_COLOR_SETTING: '0,128,255'})

    assert set_pixel_highlight_color(settings, None) is None

    assert settings.values[PIXEL_HIGHLIGHT_COLOR_SETTING] == ''
    assert get_pixel_highlight_color(settings) is None


def test_storing_something_that_is_not_a_colour_clears_the_preference():
    """A bad value must not be left behind for every later image load to trip over."""
    settings = _Settings(**{PIXEL_HIGHLIGHT_COLOR_SETTING: '0,128,255'})

    assert set_pixel_highlight_color(settings, 'chartreuse') is None
    assert settings.values[PIXEL_HIGHLIGHT_COLOR_SETTING] == ''


def test_with_nothing_set_the_highlight_is_the_analysis_colour_at_70_percent():
    """The behaviour before the settings existed, for every reviewer who never opens them."""
    assert resolve_pixel_highlight(_Settings(), (0, 255, 0)) == ((0, 255, 0), 0.7)
    assert resolve_pixel_highlight(None, (0, 255, 0)) == ((0, 255, 0), 0.7)


def test_a_chosen_colour_and_opacity_win_over_the_analysis_colour():
    settings = _Settings(**{PIXEL_HIGHLIGHT_COLOR_SETTING: '255,255,0', PIXEL_HIGHLIGHT_OPACITY_SETTING: 40})

    assert resolve_pixel_highlight(settings, (0, 255, 0)) == ((255, 255, 0), 0.4)


@pytest.mark.parametrize('analysis_colour', [None, '', 'bogus', (1, 2)])
def test_an_analysis_without_a_usable_colour_falls_back_to_the_shared_default(analysis_colour):
    assert resolve_pixel_highlight(_Settings(), analysis_colour) == (DEFAULT_IDENTIFIER_COLOR, 0.7)


def test_the_analysis_colour_is_accepted_as_it_is_stored_in_a_result_file():
    """XmlService hands identifier_color back as a tuple; older paths as a string."""
    assert resolve_pixel_highlight(_Settings(), '(0, 85, 255)')[0] == (0, 85, 255)


def _masked_image():
    image = np.full((20, 20, 3), 200, dtype=np.uint8)
    mask = np.zeros((20, 20), dtype=np.uint8)
    mask[5:10, 5:10] = 255
    return image, mask


@pytest.mark.parametrize('alpha, expected', [
    (1.0, (255, 0, 0)),      # solid
    (0.7, (238, 60, 60)),    # 200 * 0.3 + 255 * 0.7 = 238.5, 200 * 0.3 = 60
    (0.5, (227, 100, 100)),
    (0.1, (205, 180, 180)),
])
def test_mask_highlight_blends_at_the_requested_strength(alpha, expected):
    image, mask = _masked_image()

    out = ImageHighlightService.apply_mask_highlight(image, '', (255, 0, 0), mask=mask, alpha=alpha)

    assert tuple(int(c) for c in out[7, 7]) == pytest.approx(expected, abs=1)
    assert tuple(int(c) for c in out[0, 0]) == (200, 200, 200)   # outside the mask: untouched
    assert tuple(int(c) for c in image[7, 7]) == (200, 200, 200)  # the input is not modified


def test_mask_highlight_without_a_strength_is_70_percent():
    image, mask = _masked_image()

    default = ImageHighlightService.apply_mask_highlight(image, '', (255, 0, 0), mask=mask)
    explicit = ImageHighlightService.apply_mask_highlight(image, '', (255, 0, 0), mask=mask, alpha=0.7)

    assert np.array_equal(default, explicit)


@pytest.mark.parametrize('alpha, expected', [
    (None, (238, 60, 60)),          # unusable: the default strength
    ('abc', (238, 60, 60)),
    (float('nan'), (238, 60, 60)),
    (7, (255, 0, 0)),               # past solid is solid
    (-1, (200, 200, 200)),          # below nothing is nothing
])
def test_mask_highlight_survives_an_unusable_strength(alpha, expected):
    image, mask = _masked_image()

    out = ImageHighlightService.apply_mask_highlight(image, '', (255, 0, 0), mask=mask, alpha=alpha)

    assert tuple(int(c) for c in out[7, 7]) == pytest.approx(expected, abs=1)


def _aoi_with_pixels():
    return [{'center': (7, 7), 'radius': 3, 'area': 4,
             'detected_pixels': [(6, 6), (7, 6), (6, 7), (7, 7)]}]


def test_legacy_pixel_highlight_is_solid_unless_told_otherwise():
    """Callers that pass no strength keep the solid highlight this path always drew."""
    image = np.full((20, 20, 3), 200, dtype=np.uint8)

    out = ImageHighlightService.highlight_aoi_pixels(image, _aoi_with_pixels(), (255, 0, 0))

    assert tuple(int(c) for c in out[7, 7]) == (255, 0, 0)
    assert tuple(int(c) for c in out[0, 0]) == (200, 200, 200)


def test_legacy_pixel_highlight_blends_at_the_requested_strength():
    image = np.full((20, 20, 3), 200, dtype=np.uint8)

    out = ImageHighlightService.highlight_aoi_pixels(image, _aoi_with_pixels(), (255, 0, 0), 0.5)

    assert tuple(int(c) for c in out[6, 6]) == pytest.approx((227, 100, 100), abs=1)
    assert tuple(int(c) for c in out[0, 0]) == (200, 200, 200)
    assert tuple(int(c) for c in image[6, 6]) == (200, 200, 200)
