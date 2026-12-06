"""
Comprehensive tests for BackfillCacheService.

Tests cache regeneration functionality.
"""

import pytest
import tempfile
import os
from unittest.mock import patch, MagicMock
from PySide6.QtCore import QObject
from core.services.cache.BackfillCacheService import BackfillCacheService


@pytest.fixture
def backfill_cache_service():
    """Fixture providing a BackfillCacheService instance."""
    return BackfillCacheService()


def test_backfill_cache_service_initialization(backfill_cache_service):
    """Test BackfillCacheService initialization."""
    assert backfill_cache_service is not None
    assert backfill_cache_service.cancelled is False


def test_backfill_cache_service_signals(backfill_cache_service):
    """Test that signals are properly defined."""
    assert hasattr(backfill_cache_service, 'progress_message')
    assert hasattr(backfill_cache_service, 'progress_percent')
    assert hasattr(backfill_cache_service, 'complete')
    assert hasattr(backfill_cache_service, 'error')


def test_regenerate_cache_invalid_path(backfill_cache_service):
    """Test regenerating cache with invalid XML path."""
    result = backfill_cache_service.regenerate_cache('/nonexistent/path.xml')

    assert result is False


def test_backfill_cache_service_cancellation(backfill_cache_service):
    """Test cancellation functionality."""
    assert backfill_cache_service.cancelled is False
    backfill_cache_service.cancelled = True
    assert backfill_cache_service.cancelled is True


def _dataset_with_one_aoi(tmp_path, bgr):
    """Write a small uniform JPEG and a results XML holding one AOI on it."""
    import cv2
    import numpy as np
    image_path = tmp_path / "frame.jpg"
    pixels = np.zeros((80, 80, 3), dtype=np.uint8)
    pixels[:, :] = bgr
    assert cv2.imwrite(str(image_path), pixels, [cv2.IMWRITE_JPEG_QUALITY, 100])
    xml_path = tmp_path / "ADIAT_Data.xml"
    xml_path.write_text(
        '<data><settings thermal="False"/><images>'
        '<image path="frame.jpg"><areas_of_interest center="(40, 40)" radius="6" area="100"/></image>'
        '</images></data>'
    )
    return xml_path


def test_regenerate_cache_writes_average_color_to_xml(backfill_cache_service, tmp_path):
    """Regenerating caches upgrades a result file so the viewer's color filter
    can tell a colorless AOI from a red one (both are stored with hue 0)."""
    from core.services.XmlService import XmlService
    from core.services.image.AOIService import AOIService
    xml_path = _dataset_with_one_aoi(tmp_path, bgr=(128, 128, 128))

    assert backfill_cache_service.regenerate_cache(str(xml_path)) is True

    color_info = XmlService(str(xml_path)).get_images()[0]["areas_of_interest"][0]["color_info"]
    assert color_info["avg_rgb"] == (128, 128, 128)
    assert AOIService.matching_hue(color_info) is None
    assert 'color_avg_rgb="(128, 128, 128)"' in xml_path.read_text()


def test_regenerate_cache_keeps_hue_of_colored_aoi(backfill_cache_service, tmp_path):
    from core.services.XmlService import XmlService
    from core.services.image.AOIService import AOIService
    xml_path = _dataset_with_one_aoi(tmp_path, bgr=(220, 10, 10))   # BGR blue

    assert backfill_cache_service.regenerate_cache(str(xml_path)) is True

    color_info = XmlService(str(xml_path)).get_images()[0]["areas_of_interest"][0]["color_info"]
    red, green, blue = color_info["avg_rgb"]      # JPEG may shift a level or two
    assert blue > 200 and red < 30 and green < 30
    assert AOIService.matching_hue(color_info) == pytest.approx(240.0, abs=3)
