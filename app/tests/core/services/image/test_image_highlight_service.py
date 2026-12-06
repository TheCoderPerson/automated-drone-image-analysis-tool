"""
Comprehensive tests for ImageHighlightService.

Tests image highlighting and augmentation functionality.
"""

import pytest
import numpy as np
from unittest.mock import patch, MagicMock
from core.services.image.ImageHighlightService import ImageHighlightService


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
