"""Thumbnails of AOIs at the image edge must not be stretched.

A thumbnail shows the square around an AOI. Near the image edge part of that
square lies outside the image, so the crop comes out rectangular; resizing the
rectangle to a square thumbnail distorted the target. The crop is now padded
back to the square it was cut from (ThumbnailCacheService.pad_crop_to_square).

Also covers ThumbnailWorker reporting failures to its caller.
"""

import cv2
import numpy as np
import pytest
from unittest.mock import MagicMock

from core.services.cache.BackfillCacheService import BackfillCacheService
from core.services.cache.ThumbnailCacheService import ThumbnailCacheService, ThumbnailWorker

PAD = ThumbnailCacheService.EDGE_PAD_VALUE

# A white disc of radius 20 whose centre is 10 px from the LEFT edge of a
# black 400x300 image. The thumbnail square (radius + 10 either side) spans
# x = -20..40, so a third of it lies off the image.
EDGE_AOI = {'center': (10, 150), 'radius': 20, 'area': 1256.0}


def _edge_image():
    image = np.zeros((300, 400, 3), dtype=np.uint8)
    cv2.circle(image, EDGE_AOI['center'], EDGE_AOI['radius'], (255, 255, 255), -1)
    return image


def assert_edge_thumbnail_is_not_stretched(thumbnail):
    """Check a 180x180 thumbnail of EDGE_AOI: 1 image pixel = 3 thumbnail pixels."""
    assert thumbnail.shape[:2] == (180, 180)
    grey = thumbnail if thumbnail.ndim == 2 else thumbnail[:, :, 0].astype(int)

    # The AOI centre is the thumbnail centre.
    assert grey[90, 90] > 200
    # Off-image part of the square (left third, x < 60) is padding, not
    # stretched image. Stop short of the boundary, where resampling rings.
    assert np.all(np.abs(grey[:, :45].astype(int) - PAD) <= 2)
    # The disc keeps its radius of 20 px = 60 thumbnail px in both directions.
    assert grey[90, 140] > 200 and grey[90, 160] < 50      # right edge near x=150
    assert grey[40, 90] > 200 and grey[20, 90] < 50        # top edge near y=30
    assert grey[140, 90] > 200 and grey[160, 90] < 50      # bottom edge near y=150


# ---------------------------------------------------------------------------
# pad_crop_to_square
# ---------------------------------------------------------------------------

def test_square_crop_is_returned_unchanged():
    crop = np.ones((60, 60, 3), dtype=np.uint8)
    assert ThumbnailCacheService.pad_crop_to_square(crop, 0, 0, 60) is crop


def test_crop_clipped_on_the_left_is_padded_on_the_left():
    crop = np.full((60, 40, 3), 200, dtype=np.uint8)

    square = ThumbnailCacheService.pad_crop_to_square(crop, 20, 0, 60)

    assert square.shape == (60, 60, 3)
    assert np.all(square[:, :20] == PAD)
    assert np.all(square[:, 20:] == 200)


def test_crop_clipped_on_the_right_and_bottom_is_padded_there():
    crop = np.full((45, 40, 3), 200, dtype=np.uint8)

    square = ThumbnailCacheService.pad_crop_to_square(crop, 0, 0, 60)

    assert np.all(square[:45, :40] == 200)
    assert np.all(square[45:, :] == PAD)
    assert np.all(square[:, 40:] == PAD)


def test_crop_clipped_at_a_corner_keeps_the_aoi_centred():
    crop = np.full((40, 40), 200, dtype=np.uint8)

    square = ThumbnailCacheService.pad_crop_to_square(crop, 20, 20, 60)

    assert np.all(square[20:, 20:] == 200)
    assert np.all(square[:20, :] == PAD)
    assert np.all(square[:, :20] == PAD)


@pytest.mark.parametrize("shape, dtype", [
    ((60, 40), np.uint8),        # greyscale
    ((60, 40, 4), np.uint8),     # with alpha
    ((60, 40), np.uint16),       # 16-bit thermal
])
def test_padding_preserves_channels_and_dtype(shape, dtype):
    crop = np.full(shape, 7, dtype=dtype)

    square = ThumbnailCacheService.pad_crop_to_square(crop, 20, 0, 60)

    assert square.shape == (60, 60) + shape[2:]
    assert square.dtype == dtype


def test_crop_larger_than_the_square_is_cut_down_not_an_error():
    crop = np.full((70, 65, 3), 200, dtype=np.uint8)

    square = ThumbnailCacheService.pad_crop_to_square(crop, 0, 0, 60)

    assert square.shape == (60, 60, 3)
    assert np.all(square == 200)


# ---------------------------------------------------------------------------
# The three places that produce thumbnails
# ---------------------------------------------------------------------------

def test_viewer_generated_thumbnail_of_edge_aoi_is_not_stretched(tmp_path):
    image_path = tmp_path / "frame.png"
    cv2.imwrite(str(image_path), _edge_image())
    service = ThumbnailCacheService(dataset_cache_dir=str(tmp_path / ".thumbnails"))

    thumbnail = service.extract_aoi_region_fast(str(image_path), EDGE_AOI)

    assert_edge_thumbnail_is_not_stretched(thumbnail)


def test_viewer_generated_thumbnail_of_interior_aoi_is_unpadded(tmp_path):
    image = np.full((300, 400, 3), 200, dtype=np.uint8)
    image_path = tmp_path / "frame.png"
    cv2.imwrite(str(image_path), image)
    service = ThumbnailCacheService(dataset_cache_dir=str(tmp_path / ".thumbnails"))

    thumbnail = service.extract_aoi_region_fast(str(image_path), {'center': (200, 150), 'radius': 20})

    assert np.all(thumbnail == 200)


def test_aoi_entirely_outside_the_image_yields_no_thumbnail(tmp_path):
    image_path = tmp_path / "frame.png"
    cv2.imwrite(str(image_path), _edge_image())
    service = ThumbnailCacheService(dataset_cache_dir=str(tmp_path / ".thumbnails"))

    assert service.extract_aoi_region_fast(str(image_path), {'center': (900, 900), 'radius': 20}) is None


def test_backfilled_thumbnail_of_edge_aoi_is_not_stretched(tmp_path):
    image = _edge_image()
    image_path = tmp_path / "frame.jpg"  # the backfill reads EXIF, so a JPEG
    cv2.imwrite(str(image_path), image)
    thumbnail_service = ThumbnailCacheService(dataset_cache_dir=str(tmp_path / ".thumbnails"))
    thumbnail_service.save_thumbnail_from_array = MagicMock()

    BackfillCacheService()._generate_aoi_cache(
        img=image, image_path=str(image_path), image_data={'path': str(image_path)},
        areas_of_interest=[dict(EDGE_AOI)], thumbnail_service=thumbnail_service,
        color_service=MagicMock())

    thumbnail_service.save_thumbnail_from_array.assert_called_once()
    assert_edge_thumbnail_is_not_stretched(thumbnail_service.save_thumbnail_from_array.call_args.args[2])


# ---------------------------------------------------------------------------
# ThumbnailWorker always answers its caller
# ---------------------------------------------------------------------------

def test_worker_reports_success():
    cache = MagicMock()
    cache.get_cache_key.return_value = "key"
    cache.get_thumbnail.return_value = "icon"
    callback = MagicMock()

    ThumbnailWorker(cache, "/data/a.jpg", {'center': (1, 1)}, callback=callback).run()

    callback.assert_called_once_with("key", "icon")


def test_worker_reports_failure_instead_of_going_silent():
    cache = MagicMock()
    cache.get_cache_key.return_value = "key"
    cache.get_thumbnail.side_effect = OSError("file vanished")
    callback = MagicMock()

    ThumbnailWorker(cache, "/data/a.jpg", {'center': (1, 1)}, callback=callback).run()

    callback.assert_called_once_with("key", None)
    cache.logger.error.assert_called_once()
    assert "/data/a.jpg" in cache.logger.error.call_args.args[0]


def test_worker_survives_a_failing_callback():
    cache = MagicMock()
    callback = MagicMock(side_effect=RuntimeError("receiver deleted"))

    ThumbnailWorker(cache, "/data/a.jpg", {'center': (1, 1)}, callback=callback).run()

    cache.logger.error.assert_called_once()
