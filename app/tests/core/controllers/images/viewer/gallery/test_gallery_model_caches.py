"""AOIGalleryModel caches: kept across filter passes, dropped per image on edits."""

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def gallery_model(app):
    with patch("core.controllers.images.viewer.gallery.AOIGalleryModel.ThumbnailLoader"):
        from core.controllers.images.viewer.gallery.AOIGalleryModel import AOIGalleryModel
        model = AOIGalleryModel()
    model.viewer = MagicMock()
    model.viewer.images = [{'path': 'a.jpg'}, {'path': 'b.jpg'}]
    yield model
    model.thumbnail_loader = None
    model.viewer = None


def test_invalidate_image_drops_only_that_image(gallery_model):
    for cache in (gallery_model.thumbnail_cache, gallery_model._color_info_cache,
                  gallery_model._temperature_info_cache):
        cache.update({(0, 0): 'a', (0, 1): 'b', (1, 0): 'c'})

    gallery_model.invalidate_image(0)

    for cache in (gallery_model.thumbnail_cache, gallery_model._color_info_cache,
                  gallery_model._temperature_info_cache):
        assert cache == {(1, 0): 'c'}


def test_clear_cache_clears_temperatures_too(gallery_model):
    gallery_model._temperature_info_cache[(0, 0)] = 20.0
    gallery_model._color_info_cache[(0, 0)] = {}

    gallery_model.clear_cache()

    assert gallery_model._temperature_info_cache == {}
    assert gallery_model._color_info_cache == {}


def test_colour_pass_skips_known_colours_and_opens_each_image_once(gallery_model):
    stored = {'rgb': (0, 255, 0), 'hex': '#00ff00', 'hue_degrees': 120}
    gallery_model._color_info_cache[(0, 0)] = {'hue_degrees': 10}
    gallery_model.aoi_items = [
        (0, 0, {'center': (1, 1), 'radius': 1}),           # already cached
        (0, 1, {'center': (1, 1), 'radius': 1, 'color_info': stored}),  # stored on the AOI
        (1, 0, {'center': (1, 1), 'radius': 1}),           # needs the image
        (1, 1, {'center': (2, 2), 'radius': 1}),           # same image
    ]
    service = MagicMock()
    service.get_aoi_representative_color.return_value = {
        'rgb': (255, 0, 0), 'hex': '#ff0000', 'hue_degrees': 0, 'avg_rgb': (200, 20, 20)}

    with patch("core.controllers.images.viewer.gallery.AOIGalleryModel.AOIService", return_value=service) as factory:
        gallery_model._precalculate_color_info()

    factory.assert_called_once_with({'path': 'b.jpg'}, img_array=None)
    assert service.get_aoi_representative_color.call_count == 2
    assert gallery_model._color_info_cache[(0, 0)] == {'hue_degrees': 10}
    assert gallery_model._color_info_cache[(0, 1)] is stored
    assert gallery_model._color_info_cache[(1, 0)]['avg_rgb'] == (200, 20, 20)


def test_colour_pass_does_not_retry_a_known_miss(gallery_model):
    gallery_model._color_info_cache[(0, 0)] = None
    gallery_model.aoi_items = [(0, 0, {'center': (1, 1), 'radius': 1})]

    with patch("core.controllers.images.viewer.gallery.AOIGalleryModel.AOIService") as factory:
        gallery_model._precalculate_color_info()

    factory.assert_not_called()


def test_colour_pass_with_no_aois_still_reports_completion(gallery_model):
    """The gallery hides its loading overlay on this signal; with no AOIs it never came."""
    completed = MagicMock()
    gallery_model.color_calc_complete.connect(completed)
    gallery_model.aoi_items = []

    gallery_model._precalculate_color_info()

    completed.assert_called_once()
