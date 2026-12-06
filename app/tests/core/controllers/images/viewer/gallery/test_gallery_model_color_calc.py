"""Tests for AOIGalleryModel color pre-calculation signalling."""

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def gallery_model(app):
    """An AOIGalleryModel with the background thumbnail loader patched out."""
    with patch("core.controllers.images.viewer.gallery.AOIGalleryModel.ThumbnailLoader"):
        from core.controllers.images.viewer.gallery.AOIGalleryModel import AOIGalleryModel
        model = AOIGalleryModel()
    viewer = MagicMock()
    viewer.images = [{'name': 'DJI_0001.JPG'}]
    model.viewer = viewer
    yield model
    # Break the mock <-> bound-slot reference cycle while QApplication is alive.
    model.thumbnail_loader = None
    model.viewer = None


def test_color_calc_complete_fires_when_there_is_nothing_to_calculate(gallery_model, qtbot):
    """GalleryController takes its loading overlay down on this signal; an
    empty dataset used to return without emitting and left the overlay up."""
    gallery_model.aoi_items = []

    with qtbot.waitSignal(gallery_model.color_calc_complete, timeout=1000):
        gallery_model._precalculate_color_info()


def test_color_calc_complete_fires_without_a_viewer(gallery_model, qtbot):
    gallery_model.viewer = None
    gallery_model.aoi_items = [(0, 0, {'center': (1, 1), 'radius': 1, 'area': 1})]

    with qtbot.waitSignal(gallery_model.color_calc_complete, timeout=1000):
        gallery_model._precalculate_color_info()


def test_color_calc_complete_fires_after_a_normal_calculation(gallery_model, qtbot):
    color = {'rgb': (255, 0, 0), 'hex': '#ff0000', 'hue_degrees': 0.0}
    gallery_model.aoi_items = [(0, 0, {'center': (1, 1), 'radius': 1, 'area': 1, 'color_info': color})]

    with qtbot.waitSignal(gallery_model.color_calc_complete, timeout=1000):
        gallery_model._precalculate_color_info()

    assert gallery_model._color_info_cache[(0, 0)] == color
