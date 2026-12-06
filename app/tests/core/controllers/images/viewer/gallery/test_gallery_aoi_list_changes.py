"""Tests for the gallery after an AOI is deleted from or added to an image.

Each gallery tile is addressed by (image index, AOI index). Deleting an AOI
shifts the AOI index of every later AOI on that image; nothing rebuilt the
gallery model, so the tile for AOI #2 flagged AOI #3, the deleted AOI kept its
tile and a newly drawn AOI never got one.
"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PySide6.QtGui import QIcon, QPixmap

_GALLERY = "core.controllers.images.viewer.gallery.GalleryController"
_LOADER = "core.controllers.images.viewer.gallery.ThumbnailLoader"


def _images():
    """Two images x three AOIs, numbered 1..6, colours already known."""
    images = []
    number = 1
    for name in ("a.jpg", "b.jpg"):
        aois = []
        for index in range(3):
            aois.append({
                "center": (10 + 20 * index, 10), "radius": 5, "area": 100 + number,
                "number": number, "flagged": False,
                "color_info": {"rgb": (255, 0, 0), "hex": "#ff0000", "hue_degrees": 0},
            })
            number += 1
        images.append({"path": name, "name": name, "areas_of_interest": aois})
    return images


@pytest.fixture
def gallery(app):
    """A GalleryController over the real AOIGalleryModel, without the view."""
    parent = MagicMock()
    parent.images = _images()
    parent.alternative_cache_dir = None
    parent.xml_path = None
    parent.gallery_mode = True
    parent.is_thermal = False
    with patch(f"{_GALLERY}.GalleryUIComponent"):
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        controller = GalleryController(parent)
    controller.ui_component.gallery_view = None      # no view until a test attaches one
    controller.load_all_aois()
    yield controller
    controller.model.cleanup()
    controller.model.viewer = None
    controller.parent = None


def _tiles(controller):
    """[(image_idx, aoi_idx, AOI number)] for every row of the model."""
    model = controller.model
    return sorted(
        (info[0], info[1], info[2]["number"])
        for info in (model.get_aoi_info(model.index(row, 0)) for row in range(model.rowCount()))
    )


def _assert_tiles_address_their_own_aoi(controller):
    """The invariant every gallery action relies on."""
    model = controller.model
    for row in range(model.rowCount()):
        image_idx, aoi_idx, aoi = model.get_aoi_info(model.index(row, 0))
        assert controller.parent.images[image_idx]["areas_of_interest"][aoi_idx] is aoi
        assert model.aoi_to_row[(image_idx, aoi_idx)] == row


def test_gallery_tiles_follow_a_deleted_aoi(gallery):
    assert len(_tiles(gallery)) == 6
    gallery.parent.images[0]["areas_of_interest"].pop(0)        # AOI #1 deleted

    gallery.on_aoi_list_changed()

    assert _tiles(gallery) == [(0, 0, 2), (0, 1, 3), (1, 0, 4), (1, 1, 5), (1, 2, 6)]
    _assert_tiles_address_their_own_aoi(gallery)


def test_flagging_a_tile_after_a_delete_flags_that_tile(gallery):
    """The regression: F on the tile labelled AOI #2 flagged AOI #3."""
    images = gallery.parent.images
    images[0]["areas_of_interest"].pop(0)
    gallery.on_aoi_list_changed()
    aoi_controller = gallery.parent.aoi_controller
    aoi_controller.flagged_aois = {}
    aoi_controller.unmark_duplicate.return_value = False
    model = gallery.model
    row = next(r for r in range(model.rowCount())
               if model.get_aoi_info(model.index(r, 0))[2]["number"] == 2)
    gallery.ui_component.gallery_view = MagicMock()
    gallery.ui_component.gallery_view.currentIndex.return_value = model.index(row, 0)

    gallery.toggle_aoi_flag()

    flagged = [aoi["number"] for image in images for aoi in image["areas_of_interest"] if aoi["flagged"]]
    assert flagged == [2]
    aoi_controller.save_flagged_aoi_to_xml.assert_called_once_with(0, 0, True)


def test_gallery_gets_a_tile_for_a_new_aoi(gallery):
    gallery.parent.images[1]["areas_of_interest"].append(
        {"center": (90, 90), "radius": 8, "area": 50, "number": 7, "flagged": False, "user_created": True,
         "color_info": {"rgb": (0, 255, 0), "hex": "#00ff00", "hue_degrees": 120}})

    gallery.on_aoi_list_changed()

    assert (1, 3, 7) in _tiles(gallery)
    _assert_tiles_address_their_own_aoi(gallery)


# ---------------------------------------------------------------------------
# AOIController tells the gallery
# ---------------------------------------------------------------------------

@pytest.fixture
def aoi_controller():
    parent = MagicMock()
    parent.images = _images()
    parent.current_image = 0
    parent.gallery_mode = False
    parent.current_image_array = np.zeros((100, 100, 3), dtype=np.uint8)
    for image in parent.images:
        image.pop("xml", None)
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        return AOIController(parent)


def _calls(parent):
    """Names of the parent calls of interest, in order."""
    return [name for name, _args, _kwargs in parent.mock_calls
            if name in ("gallery_controller.on_aoi_list_changed", "_load_image")]


def test_deleting_an_aoi_rebuilds_the_gallery(aoi_controller):
    from PySide6.QtWidgets import QMessageBox
    parent = aoi_controller.parent
    parent.images[0]["areas_of_interest"][0]["user_created"] = True

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox.question",
               return_value=QMessageBox.Yes):
        aoi_controller.delete_aoi(0)

    assert [aoi["number"] for aoi in parent.images[0]["areas_of_interest"]] == [2, 3]
    # Before the image reload, which prefetches gallery thumbnails by index.
    assert _calls(parent) == ["gallery_controller.on_aoi_list_changed", "_load_image"]


def test_creating_an_aoi_rebuilds_the_gallery(aoi_controller):
    parent = aoi_controller.parent

    aoi_controller.create_aoi_from_circle(50, 50, 10)

    assert parent.images[0]["areas_of_interest"][-1]["number"] == 7
    assert _calls(parent) == ["gallery_controller.on_aoi_list_changed", "_load_image"]


def test_a_gallery_that_fails_to_rebuild_does_not_fail_the_edit(aoi_controller):
    parent = aoi_controller.parent
    parent.gallery_controller.on_aoi_list_changed.side_effect = RuntimeError("view deleted")

    aoi_controller.create_aoi_from_circle(50, 50, 10)

    assert len(parent.images[0]["areas_of_interest"]) == 4
    parent._load_image.assert_called_once()


# ---------------------------------------------------------------------------
# Thumbnails still being generated when the indices change
# ---------------------------------------------------------------------------

@pytest.fixture
def loader(app):
    from core.controllers.images.viewer.gallery.ThumbnailLoader import ThumbnailLoader
    thumbnail_loader = ThumbnailLoader()
    yield thumbnail_loader
    thumbnail_loader.shutdown()


def _icon():
    return QIcon(QPixmap(4, 4))      # an empty QIcon is falsy and never emitted


def _start_load(loader, image_idx, aoi_idx):
    """Start a load with the worker captured instead of run; return its callback."""
    with patch(f"{_LOADER}.ThumbnailWorker") as worker_cls, \
            patch.object(loader.thread_pool, "start"):
        loader._start_load(image_idx, aoi_idx, "a.jpg", {})
    return worker_cls.call_args.kwargs["callback"]


def test_a_thumbnail_started_before_the_indices_changed_is_dropped(loader):
    """It would be delivered to whichever AOI now sits at (image, index)."""
    ready = []
    loader.thumbnail_ready.connect(lambda *args: ready.append(args[:2]))
    callback = _start_load(loader, 0, 1)

    loader.invalidate()
    callback("key", _icon())

    assert ready == []


def test_a_thumbnail_is_delivered_when_nothing_changed(loader):
    ready = []
    loader.thumbnail_ready.connect(lambda *args: ready.append(args[:2]))
    callback = _start_load(loader, 0, 1)

    callback("key", _icon())

    assert ready == [(0, 1)]


def test_invalidate_lets_the_same_tile_be_queued_again(loader):
    loader.loading_set.add((0, 1))
    loader.pending_loads.append((0, 1, "a.jpg", {}))

    loader.invalidate()

    assert loader.loading_set == set()
    assert loader.pending_loads == []


def test_a_full_model_reload_invalidates_running_thumbnail_loads(gallery):
    with patch.object(gallery.model.thumbnail_loader, "invalidate") as invalidate:
        gallery.model.set_aoi_items([])
    invalidate.assert_called_once()


def test_filtering_or_sorting_keeps_running_thumbnail_loads(gallery):
    """Same AOIs, same indices: their thumbnails are still good."""
    items = list(gallery.model.aoi_items)
    with patch.object(gallery.model.thumbnail_loader, "invalidate") as invalidate:
        gallery.model.set_aoi_items(items, skip_color_calc=True, preserve_color_cache=True)
    invalidate.assert_not_called()


# ---------------------------------------------------------------------------
# A rebuild keeps the reviewer's selected tile
# ---------------------------------------------------------------------------

@pytest.fixture
def gallery_with_view(gallery, qtbot):
    """The gallery fixture with a real list view on the real model."""
    from PySide6.QtWidgets import QListView
    view = QListView()
    qtbot.addWidget(view)
    view.setModel(gallery.model)
    gallery.ui_component.gallery_view = view
    return gallery


def _select_number(controller, number):
    model = controller.model
    row = next(r for r in range(model.rowCount())
               if model.get_aoi_info(model.index(r, 0))[2]["number"] == number)
    controller.ui_component.gallery_view.setCurrentIndex(model.index(row, 0))


def _selected_number(controller):
    current = controller.ui_component.gallery_view.currentIndex()
    if not current.isValid():
        return None
    return controller.model.get_aoi_info(current)[2]["number"]


def test_saving_a_comment_keeps_the_gallery_selection(gallery_with_view):
    """Comment icon on a tile, save, then F: the rebuild had cleared the
    current tile, so F was ignored until the tile was clicked again."""
    _select_number(gallery_with_view, 5)

    gallery_with_view.refresh_gallery()          # what edit_aoi_comment calls after saving

    assert _selected_number(gallery_with_view) == 5

    aoi_controller = gallery_with_view.parent.aoi_controller
    aoi_controller.flagged_aois = {}
    aoi_controller.unmark_duplicate.return_value = False
    gallery_with_view.toggle_aoi_flag()
    aoi_controller.save_flagged_aoi_to_xml.assert_called_once_with(1, 1, True)


def test_selection_survives_an_earlier_aoi_on_the_same_image_being_deleted(gallery_with_view):
    """Found again by the AOI itself: its index key changed from (0, 2) to (0, 1)."""
    _select_number(gallery_with_view, 3)
    gallery_with_view.parent.images[0]["areas_of_interest"].pop(0)

    gallery_with_view.on_aoi_list_changed()

    assert _selected_number(gallery_with_view) == 3


def test_selection_is_dropped_when_its_aoi_is_gone(gallery_with_view):
    _select_number(gallery_with_view, 1)
    gallery_with_view.parent.images[0]["areas_of_interest"].pop(0)

    gallery_with_view.on_aoi_list_changed()

    assert _selected_number(gallery_with_view) is None


def test_refresh_without_a_selection_selects_nothing(gallery_with_view):
    gallery_with_view.refresh_gallery()

    assert _selected_number(gallery_with_view) is None


# ---------------------------------------------------------------------------
# A gallery with no AOIs still finishes loading
# ---------------------------------------------------------------------------

def test_loading_a_gallery_without_aois_takes_the_loading_overlay_down(gallery):
    """The colour pass returned without reporting completion when there was
    nothing to colour, so the "loading" overlay stayed over the AOI panel."""
    for image in gallery.parent.images:
        image["areas_of_interest"].clear()
    gallery.parent.reset_mock()
    gallery.ui_component.reset_mock()

    gallery.load_all_aois()

    gallery.parent.show_gallery_loading_overlay.assert_called_once()
    gallery.parent.hide_gallery_loading_overlay.assert_called_once()
    assert gallery._color_calc_complete_connected is False
    assert gallery.model.rowCount() == 0
    gallery.ui_component._update_count_label.assert_called_with(0)


def test_the_colour_pass_reports_completion_when_there_is_nothing_to_colour(gallery):
    done = []
    gallery.model.color_calc_complete.connect(lambda: done.append(True))
    gallery.model.aoi_items = []

    gallery.model._precalculate_color_info()

    assert done == [True]


def test_deleting_the_last_aoi_leaves_a_usable_empty_gallery(gallery):
    for image in gallery.parent.images:
        image["areas_of_interest"].clear()
    gallery.parent.reset_mock()

    gallery.on_aoi_list_changed()

    assert gallery.model.rowCount() == 0
    gallery.parent.hide_gallery_loading_overlay.assert_called_once()
