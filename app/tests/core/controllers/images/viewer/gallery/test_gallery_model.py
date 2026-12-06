"""Tests for AOIGalleryModel caching, colour pre-calculation and item text."""

import pytest
from unittest.mock import MagicMock, patch

from PySide6.QtGui import QIcon

MODEL_MODULE = "core.controllers.images.viewer.gallery.AOIGalleryModel"


@pytest.fixture
def gallery_model(app):
    """An AOIGalleryModel with the background thumbnail loader patched out."""
    with patch(f"{MODEL_MODULE}.ThumbnailLoader"):
        from core.controllers.images.viewer.gallery.AOIGalleryModel import AOIGalleryModel
        model = AOIGalleryModel()
    viewer = MagicMock()
    viewer.images = [{'name': 'DJI_0001.JPG', 'path': '/data/DJI_0001.JPG'},
                     {'name': 'DJI_0002.JPG', 'path': '/data/DJI_0002.JPG'}]
    model.viewer = viewer
    yield model
    # Break the QObject <-> mock reference cycle while QApplication is alive.
    model._batch_queue_timer.stop()
    model.thumbnail_loader = None
    model.viewer = None


def _items(count, image_idx=0, **extra):
    return [(image_idx, i, dict({'center': (10 * i, 10), 'area': 50}, **extra)) for i in range(count)]


# ---------------------------------------------------------------------------
# Item text
# ---------------------------------------------------------------------------

def test_display_text_shows_confidence_on_its_stored_percent_scale(gallery_model):
    # Confidence is stored 0-100; it used to be multiplied by 100 again.
    text = gallery_model._get_display_text(0, 0, {'number': 7, 'confidence': 87.5})
    assert text == "DJI_0001.JPG\nAOI #7 - 87.5%"


def test_tooltip_and_tile_agree_on_confidence(gallery_model):
    aoi = {'number': 7, 'confidence': 87.5, 'center': (1, 2)}
    assert "87.5%" in gallery_model._get_display_text(0, 0, aoi)
    assert "Confidence: 87.5%" in gallery_model._get_tooltip_text(0, 0, aoi)


def test_tooltip_shows_hue_in_whole_degrees(gallery_model):
    # Reloaded from XML the hue is a float.
    gallery_model._color_info_cache[(0, 0)] = {'hue_degrees': 123.6, 'hex': '#00ff10', 'rgb': (0, 255, 16)}
    text = gallery_model._get_tooltip_text(0, 0, {'number': 1, 'center': (1, 2)})
    assert "Hue: 124° (#00ff10)" in text


# ---------------------------------------------------------------------------
# In-memory thumbnails: bounded, and kept across sort/filter
# ---------------------------------------------------------------------------

def test_thumbnail_cache_is_bounded_and_drops_least_recently_used(gallery_model):
    gallery_model.MAX_MEMORY_THUMBNAILS = 3
    for aoi_idx in range(3):
        gallery_model._on_thumbnail_ready(0, aoi_idx, QIcon())

    # Using (0, 0) makes (0, 1) the least recently used.
    gallery_model._get_thumbnail_icon(0, 0, {})
    gallery_model._on_thumbnail_ready(0, 3, QIcon())

    assert list(gallery_model.thumbnail_cache) == [(0, 2), (0, 0), (0, 3)]


def test_sort_or_filter_keeps_thumbnails_and_running_loads(gallery_model):
    gallery_model.set_aoi_items(_items(4), skip_color_calc=True)
    for aoi_idx in range(4):
        gallery_model._on_thumbnail_ready(0, aoi_idx, QIcon())
    gallery_model.thumbnail_loader.clear_queue.reset_mock()

    # Filtered down to two AOIs, then the filter is cleared again.
    gallery_model.set_aoi_items(_items(4)[2:], skip_color_calc=True, preserve_color_cache=True)
    gallery_model.set_aoi_items(_items(4), skip_color_calc=True, preserve_color_cache=True)

    assert set(gallery_model.thumbnail_cache) == {(0, 0), (0, 1), (0, 2), (0, 3)}
    gallery_model.thumbnail_loader.clear_queue.assert_not_called()


def test_structure_change_discards_position_keyed_caches(gallery_model):
    gallery_model.set_aoi_items(_items(3), skip_color_calc=True)
    gallery_model._on_thumbnail_ready(0, 1, QIcon())
    gallery_model._color_info_cache[(0, 1)] = {'hex': '#fff'}
    gallery_model.thumbnail_loader.clear_queue.reset_mock()

    gallery_model.set_aoi_items(_items(2), skip_color_calc=True, preserve_color_cache=False)

    assert len(gallery_model.thumbnail_cache) == 0
    assert gallery_model._color_info_cache == {}
    gallery_model.thumbnail_loader.clear_queue.assert_called_once()


def test_row_lookup_is_rebuilt_on_every_set(gallery_model):
    items = _items(3)
    gallery_model.set_aoi_items(items, skip_color_calc=True)
    gallery_model.set_aoi_items(list(reversed(items)), skip_color_calc=True, preserve_color_cache=True)

    assert gallery_model.aoi_to_row == {(0, 2): 0, (0, 1): 1, (0, 0): 2}


# ---------------------------------------------------------------------------
# Colour pre-calculation
# ---------------------------------------------------------------------------

def _completions(model):
    done = []
    model.color_calc_complete.connect(lambda: done.append(True))
    return done


def test_empty_gallery_still_reports_colour_calculation_complete(gallery_model):
    # The loading overlay is taken down by this signal; a filter matching
    # nothing used to leave the overlay up for good.
    done = _completions(gallery_model)
    gallery_model.set_aoi_items([], skip_color_calc=True)

    gallery_model._precalculate_color_info()

    assert done == [True]


def test_stored_colours_are_used_without_decoding_any_image(gallery_model):
    done = _completions(gallery_model)
    colour = {'rgb': (1, 2, 3), 'hex': '#010203', 'hue_degrees': 210}
    gallery_model.set_aoi_items(_items(3, color_info=colour), skip_color_calc=True)

    with patch(f"{MODEL_MODULE}.AOIService") as service_cls:
        gallery_model._precalculate_color_info()

    service_cls.assert_not_called()
    assert gallery_model._get_color_info(0, 2) == colour
    assert done == [True]


def test_only_one_image_is_held_while_calculating_colours(gallery_model):
    class FakeAOIService:
        """Stands in for AOIService, which holds a fully decoded image."""
        created = 0
        alive = 0
        peak = 0

        def __init__(self, image):
            cls = type(self)
            cls.created += 1
            cls.alive += 1
            cls.peak = max(cls.peak, cls.alive)

        def __del__(self):
            type(self).alive -= 1

        def get_aoi_representative_color(self, aoi):
            return {'rgb': (9, 9, 9), 'hex': '#090909', 'hue_degrees': 0}

    gallery_model.set_aoi_items(_items(2, image_idx=0) + _items(2, image_idx=1), skip_color_calc=True)

    with patch(f"{MODEL_MODULE}.AOIService", FakeAOIService):
        gallery_model._precalculate_color_info()

    assert FakeAOIService.created == 2   # one per image, not one per AOI
    assert FakeAOIService.peak == 1      # never two decoded images at once
    assert FakeAOIService.alive == 0     # nothing retained afterwards
    assert not hasattr(gallery_model, '_aoi_service_cache')


def test_calculated_colours_follow_the_aoi_when_positions_change(gallery_model):
    first, second = {'center': (1, 1)}, {'center': (2, 2)}
    gallery_model.set_aoi_items([(0, 0, first), (0, 1, second)], skip_color_calc=True)
    service = MagicMock()
    service.get_aoi_representative_color.side_effect = [
        {'rgb': (1, 0, 0), 'hex': '#010000', 'hue_degrees': 0},
        {'rgb': (2, 0, 0), 'hex': '#020000', 'hue_degrees': 0},
    ]
    with patch(f"{MODEL_MODULE}.AOIService", return_value=service):
        gallery_model._precalculate_color_info()

    # "first" is deleted: "second" moves to position 0.
    gallery_model.set_aoi_items([(0, 0, second)], skip_color_calc=True, preserve_color_cache=False)
    with patch(f"{MODEL_MODULE}.AOIService") as service_cls:
        gallery_model._precalculate_color_info()

    service_cls.assert_not_called()  # remembered, not recalculated
    assert gallery_model._get_color_info(0, 0)['hex'] == '#020000'


def test_colour_calculation_error_still_completes(gallery_model):
    done = _completions(gallery_model)
    gallery_model.set_aoi_items(_items(1), skip_color_calc=True)

    with patch(f"{MODEL_MODULE}.AOIService", side_effect=OSError("image unreadable")):
        gallery_model._precalculate_color_info()

    assert done == [True]


def test_cancelled_colour_calculation_does_not_report_complete(gallery_model):
    done = _completions(gallery_model)
    gallery_model.set_aoi_items(_items(3), skip_color_calc=True)
    service = MagicMock()

    def cancel_after_first(aoi):
        gallery_model.cancel_color_calculation()
        return None
    service.get_aoi_representative_color.side_effect = cancel_after_first

    with patch(f"{MODEL_MODULE}.AOIService", return_value=service):
        gallery_model._precalculate_color_info()

    assert done == []
    assert service.get_aoi_representative_color.call_count == 1
