"""pytest-qt coverage for sorting in the AOI gallery.

Runs the real GalleryController + AOIGalleryModel + GalleryUIComponent (see the
``sort_viewer`` fixture) so the tests pin what a sort change costs and what it
does to the reviewer's place in the gallery, not only the resulting order.
"""

from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtGui import QIcon, QPixmap

from .._aoi_sort_helpers import make_aoi

PROCESS_EVENTS = "core.controllers.images.viewer.gallery.AOIGalleryModel.QApplication.processEvents"


def _two_images():
    return [
        {"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
            make_aoi(center=(300, 20), area=30, number=1, hue=10, confidence=80.0),
            make_aoi(center=(100, 200), area=10, number=2, hue=120),
            make_aoi(center=(200, 100), area=20, number=3, hue=240, confidence=50.0),
        ]},
        {"path": "b.jpg", "name": "b.jpg", "areas_of_interest": [
            make_aoi(center=(50, 300), area=25, number=4, hue=60, confidence=65.0),
            make_aoi(center=(350, 50), area=5, number=5, hue=300, confidence=95.0),
        ]},
    ]


def _open_gallery(sort_viewer, images=None, **kwargs):
    """A viewer in gallery mode with the gallery loaded."""
    viewer = sort_viewer(images if images is not None else _two_images(), gallery=True, **kwargs)
    viewer.gallery_controller.load_all_aois()
    return viewer


def _spy_on_loading(viewer):
    """Wrap the expensive steps of a full gallery load so tests can count them."""
    gallery = viewer.gallery_controller
    gallery.load_all_aois = MagicMock(wraps=gallery.load_all_aois)
    gallery.model._precalculate_color_info = MagicMock(wraps=gallery.model._precalculate_color_info)
    viewer.show_gallery_loading_overlay = MagicMock(wraps=viewer.show_gallery_loading_overlay)
    resets = []
    gallery.model.modelReset.connect(lambda: resets.append(1))
    return resets


def _select_row(viewer, row):
    gallery = viewer.gallery_controller
    gallery.ui_component.gallery_view.setCurrentIndex(gallery.model.index(row, 0))


def _selected(viewer):
    gallery = viewer.gallery_controller
    index = gallery.ui_component.gallery_view.currentIndex()
    if not index.isValid():
        return None
    image_idx, aoi_idx, _ = gallery.model.get_aoi_info(index)
    return image_idx, aoi_idx


# ---------------------------------------------------------------------------
# Ordering rules match the single-image list
# ---------------------------------------------------------------------------

def test_sorting_an_open_but_unloaded_gallery_loads_it_sorted(sort_viewer):
    viewer = sort_viewer(_two_images(), gallery=True)
    viewer.gallery_controller.set_sort_method("area_asc")

    assert viewer.gallery_order() == [(1, 1), (0, 1), (0, 2), (1, 0), (0, 0)]


@pytest.mark.parametrize("method, expected", [
    ("confidence_asc", [(0, 2), (1, 0), (0, 0), (1, 1), (0, 1)]),
    ("confidence_desc", [(1, 1), (0, 0), (1, 0), (0, 2), (0, 1)]),
])
def test_missing_confidence_sorts_last_in_the_gallery_both_ways(sort_viewer, method, expected):
    viewer = _open_gallery(sort_viewer)

    viewer.gallery_controller.set_sort_method(method)

    assert viewer.gallery_order() == expected


@pytest.mark.parametrize("method, hue", [
    ("area_asc", None), ("area_desc", None),
    ("confidence_asc", None), ("confidence_desc", None),
    ("color", 100), ("x", None), ("y", None),
])
def test_gallery_and_list_agree_on_the_order_within_an_image(sort_viewer, method, hue):
    viewer = _open_gallery(sort_viewer)
    viewer._load_image()

    viewer.aoi_controller.set_sort_method(method, hue)

    gallery_image_0 = [aoi_idx for image_idx, aoi_idx in viewer.gallery_order() if image_idx == 0]
    assert gallery_image_0 == viewer.list_order()


def test_color_sort_does_not_reorder_a_thermal_gallery(sort_viewer):
    """AOI hue is undefined on thermal images; the list ignores it, so must the gallery."""
    viewer = _open_gallery(sort_viewer, is_thermal=True)
    before = viewer.gallery_order()

    viewer.gallery_controller.set_sort_method("color", 240)

    assert viewer.gallery_order() == before


def test_unknown_sort_method_is_logged_and_leaves_the_gallery_order_alone(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    before = viewer.gallery_order()
    viewer.gallery_controller.logger = MagicMock()

    viewer.gallery_controller.set_sort_method("size")

    assert viewer.gallery_order() == before
    assert "'size'" in viewer.gallery_controller.logger.error.call_args[0][0]


def test_failure_while_reordering_is_logged_with_the_sort_method(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    gallery = viewer.gallery_controller
    gallery.logger = MagicMock()
    gallery._filter_aois_global = MagicMock(side_effect=RuntimeError("bad mask"))

    gallery.set_sort_method("area_asc")          # must not raise into the Qt slot

    message = gallery.logger.error.call_args_list[0][0][0]
    assert "'area_asc'" in message and "bad mask" in message


# ---------------------------------------------------------------------------
# What a sort change costs
# ---------------------------------------------------------------------------

def test_sorting_a_loaded_gallery_reorders_without_reloading(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    resets = _spy_on_loading(viewer)

    viewer.gallery_controller.set_sort_method("area_desc")

    assert viewer.gallery_order() == [(0, 0), (1, 0), (0, 2), (0, 1), (1, 1)]
    viewer.gallery_controller.load_all_aois.assert_not_called()
    viewer.gallery_controller.model._precalculate_color_info.assert_not_called()
    viewer.show_gallery_loading_overlay.assert_not_called()
    assert len(resets) == 1


def test_sorting_keeps_thumbnails_that_are_already_loaded(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    model = viewer.gallery_controller.model
    icons = {key: QIcon(QPixmap(8, 8)) for key in [(0, 0), (0, 1), (1, 1)]}
    model.thumbnail_cache.update(icons)

    viewer.gallery_controller.set_sort_method("area_desc")

    assert {key: model.thumbnail_cache.get(key) for key in icons} == icons


def test_sorting_in_single_image_mode_does_not_build_the_hidden_gallery(sort_viewer):
    viewer = sort_viewer(_two_images())
    viewer._load_image()
    resets = _spy_on_loading(viewer)

    viewer.choose_sort("area_asc")

    viewer.gallery_controller.load_all_aois.assert_not_called()
    assert resets == []
    assert viewer.gallery_loading_overlay is None
    # ...but the gallery knows what to show once it is opened.
    assert viewer.gallery_controller.sort_method == "area_asc"


def test_hidden_gallery_reload_does_not_cover_the_list_with_the_overlay(sort_viewer):
    """Filters are pushed to the gallery even while the single-image list shows."""
    viewer = sort_viewer(_two_images())
    viewer._load_image()

    viewer.gallery_controller.set_filters({"flagged_only": True})

    assert viewer.gallery_loading_overlay is None
    assert viewer.gallery_controller.model.rowCount() == 0   # nothing is flagged


def test_sort_change_while_a_load_is_in_flight_is_applied_by_that_load(sort_viewer):
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
        make_aoi(area=i, number=i, hue=i) for i in range(1, 31)
    ]}]
    viewer = sort_viewer(images, gallery=True)
    gallery = viewer.gallery_controller
    gallery.load_all_aois = MagicMock(wraps=gallery.load_all_aois)
    changed = []

    def user_changes_sort_mid_load():
        # processEvents is where user input gets in while colors are calculated.
        if gallery._color_calc_complete_connected and not changed:
            changed.append(True)
            gallery.set_sort_method("area_desc")

    with patch(PROCESS_EVENTS, side_effect=user_changes_sort_mid_load):
        gallery.load_all_aois()

    assert changed
    gallery.load_all_aois.assert_called_once()
    assert [aoi_idx for _, aoi_idx in viewer.gallery_order()] == list(range(29, -1, -1))


# ---------------------------------------------------------------------------
# The selected AOI survives
# ---------------------------------------------------------------------------

def test_selected_aoi_stays_selected_after_sorting(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    _select_row(viewer, 1)
    assert _selected(viewer) == (0, 1)

    viewer.gallery_controller.set_sort_method("area_desc")

    assert _selected(viewer) == (0, 1)
    assert viewer.gallery_controller.ui_component.gallery_view.currentIndex().row() == 3


def test_selected_aoi_stays_selected_through_a_full_reload(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    viewer.gallery_controller.sort_method = "area_desc"
    _select_row(viewer, 4)
    assert _selected(viewer) == (1, 1)

    viewer.gallery_controller.load_all_aois()

    assert _selected(viewer) == (1, 1)


def test_flag_shortcut_still_has_a_target_after_sorting(sort_viewer):
    """F in gallery mode acts on the current index; a lost index made it a no-op."""
    viewer = _open_gallery(sort_viewer)
    _select_row(viewer, 0)
    viewer.gallery_controller.toggle_aoi_flag_by_index = MagicMock()

    viewer.gallery_controller.set_sort_method("area_asc")
    viewer.gallery_controller.toggle_aoi_flag()

    viewer.gallery_controller.toggle_aoi_flag_by_index.assert_called_once_with(0, 0)


def test_selection_follows_the_aoi_when_an_earlier_one_is_deleted(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    _select_row(viewer, 2)                                  # image 0, AOI index 2
    selected_aoi = viewer.images[0]["areas_of_interest"][2]

    del viewer.images[0]["areas_of_interest"][0]            # indices shift down
    viewer.gallery_controller.on_aois_changed()

    assert _selected(viewer) == (0, 1)
    assert viewer.images[0]["areas_of_interest"][1] is selected_aoi


def test_selection_is_dropped_when_the_aoi_is_filtered_out(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    _select_row(viewer, 0)

    viewer.gallery_controller.set_filters({"area_min": 1000})

    assert viewer.gallery_controller.model.rowCount() == 0
    assert _selected(viewer) is None


# ---------------------------------------------------------------------------
# Empty datasets and stale data
# ---------------------------------------------------------------------------

def test_loading_overlay_is_taken_down_when_there_are_no_aois(sort_viewer):
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": []}]
    viewer = sort_viewer(images, gallery=True)

    viewer.gallery_controller.load_all_aois()

    assert viewer.gallery_loading_overlay is not None
    assert not viewer.gallery_loading_overlay.isVisible()
    assert viewer.gallery_controller._color_calc_complete_connected is False


def test_overlay_does_not_stay_up_after_sorting_an_empty_gallery(sort_viewer):
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": []}]
    viewer = sort_viewer(images, gallery=True)
    viewer.gallery_controller.load_all_aois()

    viewer.gallery_controller.set_sort_method("area_asc")

    assert not viewer.gallery_loading_overlay.isVisible()


def test_new_aoi_appears_in_an_open_gallery(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    viewer.gallery_controller.set_sort_method("area_asc")

    viewer.images[1]["areas_of_interest"].append(make_aoi(area=1, number=6, user_created=True))
    viewer.gallery_controller.on_aois_changed()

    assert viewer.gallery_order()[0] == (1, 2)
    assert viewer.gallery_controller.model.rowCount() == 6


def test_aoi_change_while_hidden_is_deferred_until_the_gallery_opens(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    viewer.gallery_mode = False                    # back in single-image mode
    viewer.images[1]["areas_of_interest"].append(make_aoi(area=1, number=6, user_created=True))
    resets = _spy_on_loading(viewer)

    viewer.gallery_controller.on_aois_changed()

    viewer.gallery_controller.load_all_aois.assert_not_called()
    assert resets == []
    assert viewer.gallery_controller._items_loaded is False


def test_sorting_while_a_loaded_gallery_is_hidden_does_no_work(sort_viewer):
    viewer = _open_gallery(sort_viewer)
    viewer.gallery_mode = False                    # back in single-image mode
    viewer._load_image()
    before = viewer.gallery_order()
    resets = _spy_on_loading(viewer)

    viewer.choose_sort("area_asc")
    viewer.choose_sort("area_desc")

    viewer.gallery_controller.load_all_aois.assert_not_called()
    assert resets == []
    assert viewer.gallery_order() == before
    assert viewer.list_order() == [0, 2, 1]        # the visible list did sort


def test_controller_notifies_the_gallery_when_an_aoi_is_created(sort_viewer):
    viewer = sort_viewer(_two_images())
    viewer._load_image()
    viewer.gallery_controller.on_aois_changed = MagicMock()

    viewer.aoi_controller.create_aoi_from_circle(120, 130, 12)

    assert viewer.images[0]["areas_of_interest"][-1]["user_created"] is True
    viewer.gallery_controller.on_aois_changed.assert_called_once_with()


def test_controller_notifies_the_gallery_when_an_aoi_is_deleted(sort_viewer):
    from PySide6.QtWidgets import QMessageBox

    images = _two_images()
    images[0]["areas_of_interest"].append(make_aoi(area=4, number=6, user_created=True))
    viewer = sort_viewer(images)
    viewer._load_image()
    viewer.gallery_controller.on_aois_changed = MagicMock()

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox.question",
               return_value=QMessageBox.Yes):
        viewer.aoi_controller.delete_aoi(3)

    assert len(viewer.images[0]["areas_of_interest"]) == 3
    viewer.gallery_controller.on_aois_changed.assert_called_once_with()


# ---------------------------------------------------------------------------
# Opening the gallery
# ---------------------------------------------------------------------------

def _hidden_gallery(sort_viewer):
    """A viewer whose gallery widget exists but is not showing."""
    viewer = sort_viewer(_two_images(), gallery=True)
    viewer.gallery_mode = False
    viewer.gallery_widget.hide()
    viewer._load_image()
    return viewer


def test_opening_the_gallery_loads_it_sorted_the_way_the_list_is(sort_viewer):
    viewer = _hidden_gallery(sort_viewer)
    viewer.choose_sort("area_asc")
    assert viewer.gallery_controller.model.rowCount() == 0

    viewer.gallery_controller.toggle_gallery_mode()

    assert viewer.gallery_mode is True
    assert viewer.gallery_order() == [(1, 1), (0, 1), (0, 2), (1, 0), (0, 0)]


def test_reopening_an_unchanged_gallery_does_not_reload_it(sort_viewer):
    viewer = _hidden_gallery(sort_viewer)
    viewer.gallery_controller.toggle_gallery_mode()         # open
    viewer.gallery_mode = False                             # close (stub: flag only)
    resets = _spy_on_loading(viewer)

    viewer.gallery_controller.toggle_gallery_mode()         # reopen

    viewer.gallery_controller.load_all_aois.assert_not_called()
    assert resets == []


def test_reopening_after_a_sort_change_reorders_without_reloading(sort_viewer):
    viewer = _hidden_gallery(sort_viewer)
    viewer.gallery_controller.toggle_gallery_mode()
    viewer.gallery_mode = False
    viewer.choose_sort("area_desc")
    resets = _spy_on_loading(viewer)

    viewer.gallery_controller.toggle_gallery_mode()

    assert viewer.gallery_order() == [(0, 0), (1, 0), (0, 2), (0, 1), (1, 1)]
    viewer.gallery_controller.load_all_aois.assert_not_called()
    assert len(resets) == 1


def test_reopening_shows_the_list_order_even_when_it_was_changed_back(sort_viewer):
    """Sort A when opened, B chosen in the gallery, back to A while hidden:
    the settings look unchanged since the last open, but the rows are in B."""
    viewer = _hidden_gallery(sort_viewer)
    viewer.choose_sort("area_asc")
    viewer.gallery_controller.toggle_gallery_mode()         # opened with A
    viewer.choose_sort("area_desc")                         # B, applied in the gallery
    assert viewer.gallery_order()[0] == (0, 0)
    viewer.gallery_mode = False
    viewer.choose_sort("area_asc")                          # back to A while hidden

    viewer.gallery_controller.toggle_gallery_mode()

    assert viewer.gallery_order() == [(1, 1), (0, 1), (0, 2), (1, 0), (0, 0)]


def test_reopening_after_aois_changed_rebuilds_the_gallery(sort_viewer):
    viewer = _hidden_gallery(sort_viewer)
    viewer.gallery_controller.toggle_gallery_mode()
    viewer.gallery_mode = False
    viewer.images[0]["areas_of_interest"].append(make_aoi(area=2, number=6, user_created=True))
    viewer.gallery_controller.on_aois_changed()

    viewer.gallery_controller.toggle_gallery_mode()

    assert viewer.gallery_controller.model.rowCount() == 6
