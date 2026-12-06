"""Tests for AOIGalleryModel colour pre-calculation and the gallery header count.

The model runs for real (only its background thumbnail loader is patched out);
the header is driven through GalleryUIComponent with real labels.
"""

import numpy as np
import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QLabel

MODEL_MODULE = "core.controllers.images.viewer.gallery.AOIGalleryModel"


@pytest.fixture
def gallery_model(qapp):
    """An AOIGalleryModel with the background thumbnail loader patched out."""
    with patch(MODEL_MODULE + ".ThumbnailLoader"):
        from core.controllers.images.viewer.gallery.AOIGalleryModel import AOIGalleryModel
        model = AOIGalleryModel()
    viewer = MagicMock()
    viewer.images = [{"name": "a.jpg"}, {"name": "b.jpg"}, {"name": "c.jpg"}]
    model.viewer = viewer
    yield model
    model.thumbnail_loader = None
    model.viewer = None


def _completions(model):
    fired = []
    model.color_calc_complete.connect(lambda: fired.append(True))
    return fired


def _aoi(**extra):
    aoi = {"center": (10, 10), "radius": 5, "area": 20}
    aoi.update(extra)
    return aoi


def _fake_color(hue=120, avg_rgb=(20, 200, 30)):
    return {"rgb": (0, 255, 0), "hex": "#00ff00", "hue_degrees": hue, "avg_rgb": avg_rgb}


# ---------------------------------------------------------------------------
# Completion is always reported
# ---------------------------------------------------------------------------

def test_empty_dataset_still_reports_completion(gallery_model):
    """Regression: with no AOIs the method returned without the completion
    signal, and the gallery's "Loading..." overlay was never taken down."""
    fired = _completions(gallery_model)
    gallery_model.set_aoi_items([], skip_color_calc=True)

    gallery_model._precalculate_color_info()

    assert fired == [True]


def test_missing_viewer_still_reports_completion(gallery_model):
    fired = _completions(gallery_model)
    gallery_model.viewer = None
    gallery_model.aoi_items = [(0, 0, _aoi())]

    gallery_model._precalculate_color_info()

    assert fired == [True]


def test_controller_hides_overlay_for_dataset_without_aois(qapp):
    """End to end through GalleryController: images but zero AOIs."""
    parent = MagicMock()
    parent.images = [{"name": "a.jpg", "areas_of_interest": []}]
    parent.alternative_cache_dir = None
    parent.xml_path = None
    parent.gallery_mode = True
    with patch(MODEL_MODULE + ".ThumbnailLoader"), \
            patch("core.controllers.images.viewer.gallery.GalleryController.GalleryUIComponent"):
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        controller = GalleryController(parent)
    try:
        controller.load_all_aois()

        parent.show_gallery_loading_overlay.assert_called_once_with()
        parent.hide_gallery_loading_overlay.assert_called_once_with()
        assert controller.total_aoi_count == 0
        assert controller._color_calc_complete_connected is False
    finally:
        controller.model.thumbnail_loader = None
        controller.model.viewer = None


# ---------------------------------------------------------------------------
# Colour calculation: stored colours, kept results, no retained images
# ---------------------------------------------------------------------------

def test_stored_color_info_is_used_without_reading_the_image(gallery_model):
    stored = _fake_color()
    gallery_model.set_aoi_items([(0, 0, _aoi(color_info=stored))], skip_color_calc=True)

    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        gallery_model._precalculate_color_info()

    service_cls.assert_not_called()
    assert gallery_model._color_info_cache[(0, 0)] is stored


def test_computed_color_includes_average_rgb(gallery_model):
    """avg_rgb is what lets the colour filter tell gray from red."""
    gallery_model.set_aoi_items([(0, 0, _aoi())], skip_color_calc=True)

    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = _fake_color(0, (128, 128, 128))
        gallery_model._precalculate_color_info()

    assert gallery_model._color_info_cache[(0, 0)] == {
        "rgb": (0, 255, 0), "hex": "#00ff00", "hue_degrees": 0, "avg_rgb": (128, 128, 128),
    }


def test_no_image_service_is_kept_after_calculation(gallery_model):
    """Regression: one AOIService (a fully decoded image) per image was parked
    in the model for the life of the viewer."""
    items = [(img, aoi, _aoi()) for img in range(3) for aoi in range(2)]
    gallery_model.set_aoi_items(items, skip_color_calc=True)

    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = _fake_color()
        gallery_model._precalculate_color_info()

    assert service_cls.call_count == 3          # one per image, not per AOI
    assert gallery_model._aoi_service_cache == {}
    assert len(gallery_model._color_info_cache) == 6


def test_reload_with_kept_cache_does_not_recompute(gallery_model):
    """A filter/sort reload reuses colours worked out on the first load."""
    items = [(0, 0, _aoi()), (0, 1, _aoi()), (1, 0, _aoi())]
    gallery_model.set_aoi_items(items, skip_color_calc=True)
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = _fake_color()
        gallery_model._precalculate_color_info()
    first = dict(gallery_model._color_info_cache)

    fired = _completions(gallery_model)
    gallery_model.set_aoi_items(list(reversed(items)), skip_color_calc=True, preserve_color_cache=True)
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        gallery_model._precalculate_color_info()

    service_cls.assert_not_called()
    assert gallery_model._color_info_cache == first
    assert fired == [True]


def test_failed_color_is_remembered_not_retried_every_reload(gallery_model):
    gallery_model.set_aoi_items([(0, 0, _aoi())], skip_color_calc=True)
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = None
        gallery_model._precalculate_color_info()
    assert gallery_model._color_info_cache == {(0, 0): None}

    gallery_model.set_aoi_items([(0, 0, _aoi())], skip_color_calc=True, preserve_color_cache=True)
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        gallery_model._precalculate_color_info()
    service_cls.assert_not_called()


def test_new_dataset_load_recomputes(gallery_model):
    """Without preserve_color_cache the caches start empty, as before."""
    gallery_model.set_aoi_items([(0, 0, _aoi())], skip_color_calc=True)
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = _fake_color()
        gallery_model._precalculate_color_info()

    gallery_model.set_aoi_items([(0, 0, _aoi())], skip_color_calc=True)
    assert gallery_model._color_info_cache == {}
    with patch(MODEL_MODULE + ".AOIService") as service_cls:
        service_cls.return_value.get_aoi_representative_color.return_value = _fake_color()
        gallery_model._precalculate_color_info()
    service_cls.assert_called_once()


def test_clear_cache_clears_every_index_keyed_cache(gallery_model):
    gallery_model.thumbnail_cache[(0, 0)] = object()
    gallery_model._color_info_cache[(0, 0)] = _fake_color()
    gallery_model._temperature_info_cache[(0, 0)] = 21.5

    gallery_model.clear_cache()

    assert gallery_model.thumbnail_cache == {}
    assert gallery_model._color_info_cache == {}
    assert gallery_model._temperature_info_cache == {}


def test_real_gray_aoi_gets_no_matching_hue_through_the_model(gallery_model):
    """Model + real AOIService on real pixels: gray is not red."""
    from core.services.image.AOIService import AOIService
    gray = np.full((60, 60, 3), 128, dtype=np.uint8)
    fake_service = MagicMock()
    fake_service.image_service.img_array = gray
    fake_service.get_aoi_representative_color.side_effect = (
        lambda aoi: AOIService.get_aoi_representative_color(fake_service, aoi))
    gallery_model.set_aoi_items([(0, 0, {"center": (30, 30), "radius": 4, "area": 30})], skip_color_calc=True)

    with patch(MODEL_MODULE + ".AOIService", return_value=fake_service):
        gallery_model._precalculate_color_info()

    info = gallery_model._color_info_cache[(0, 0)]
    assert info["avg_rgb"] == (128, 128, 128)
    assert AOIService.matching_hue(info) is None


# ---------------------------------------------------------------------------
# Header: "X of Y" while a filter hides AOIs
# ---------------------------------------------------------------------------

@pytest.fixture
def header(qtbot):
    from core.controllers.images.viewer.gallery.GalleryUIComponent import GalleryUIComponent
    parent = SimpleNamespace(gallery_mode=True, areaCountLabel=QLabel())
    controller = SimpleNamespace(parent=parent, total_aoi_count=0)
    component = GalleryUIComponent(controller)
    component.count_label = QLabel()
    qtbot.addWidget(parent.areaCountLabel)
    qtbot.addWidget(component.count_label)
    return component


def test_header_shows_filtered_of_total(header):
    """Regression: a filtered gallery showed only the filtered count, which
    read as the size of the whole dataset."""
    header._update_count_label(12, 345)

    assert header.gallery_controller.parent.areaCountLabel.text() == "12 of 345 Areas"
    assert header.count_label.text() == "12 of 345 AOIs"


def test_header_shows_plain_count_when_nothing_is_hidden(header):
    header._update_count_label(345, 345)

    assert header.gallery_controller.parent.areaCountLabel.text() == "345 Areas of Interest"
    assert header.count_label.text() == "345 AOIs"


def test_header_singular_forms(header):
    header._update_count_label(1, 1)
    assert header.gallery_controller.parent.areaCountLabel.text() == "1 Area of Interest"

    header._update_count_label(0, 1)
    assert header.gallery_controller.parent.areaCountLabel.text() == "0 of 1 Area"


def test_header_uses_controller_total_when_caller_gives_none(header):
    """Model-reset and refresh paths only know the row count."""
    header.gallery_controller.total_aoi_count = 40

    header._update_count_label(7)

    assert header.gallery_controller.parent.areaCountLabel.text() == "7 of 40 Areas"


def test_header_ignores_an_unusable_total(header):
    header.gallery_controller.total_aoi_count = MagicMock()

    header._update_count_label(7)

    assert header.gallery_controller.parent.areaCountLabel.text() == "7 Areas of Interest"


def test_header_untouched_in_single_image_mode(header):
    header.gallery_controller.parent.gallery_mode = False
    header.gallery_controller.parent.areaCountLabel.setText("3 Areas of Interest")

    header._update_count_label(12, 345)

    assert header.gallery_controller.parent.areaCountLabel.text() == "3 Areas of Interest"
