"""pytest-qt coverage for the AOI sort dropdown and the single-image AOI list.

These run the real AOIController + AOIUIComponent against a real QComboBox and
QListWidget (see the ``sort_viewer`` fixture), so they pin what a reviewer
actually sees when they change the sort, not just the ordering function.
"""

import inspect
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QWheelEvent
from PySide6.QtWidgets import QApplication

from core.controllers.images.viewer.Viewer import Viewer
from core.controllers.images.viewer.aoi.AOIController import AOIController
from .._aoi_sort_helpers import make_aoi

GET_COLOR = "core.controllers.images.viewer.aoi.AOIController.QColorDialog.getColor"


def _two_images():
    return [
        {"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
            make_aoi(center=(300, 20), area=30, number=1, hue=10, confidence=80.0),
            make_aoi(center=(100, 200), area=10, number=2, hue=120, confidence=20.0),
            make_aoi(center=(200, 100), area=20, number=3, hue=240, confidence=50.0),
        ]},
        {"path": "b.jpg", "name": "b.jpg", "areas_of_interest": [
            make_aoi(center=(50, 300), area=25, number=4, hue=60, confidence=65.0),
            make_aoi(center=(350, 50), area=5, number=5, hue=300, confidence=95.0),
        ]},
    ]


def _many_aois(count):
    return [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
        make_aoi(center=(10 + i, 10), area=count - i, number=i + 1, hue=(i * 7) % 360)
        for i in range(count)
    ]}]


def _picker(*hues):
    """Stand-in for QColorDialog.getColor returning pure colors of the given hues.

    ``None`` stands for a cancelled dialog. The initial color each call was
    opened with is recorded on ``.initial``.
    """
    answers = list(hues)
    initial = []

    def get_color(initial_color, *args, **kwargs):
        initial.append(QColor(initial_color))
        hue = answers.pop(0)
        return QColor() if hue is None else QColor.fromHsv(hue, 255, 255)

    get_color.initial = initial
    return get_color


def _is_highlighted(container):
    return "rgba(" in container.styleSheet()


def _loaded(sort_viewer, images=None, **kwargs):
    viewer = sort_viewer(images if images is not None else _two_images(), **kwargs)
    viewer._load_image()
    return viewer


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------

def test_viewer_connects_the_sort_combo_activated_signal():
    """The handler relies on ``activated`` semantics: user-only, and fired when
    the current entry is chosen again. Wiring it to currentTextChanged or
    currentIndexChanged silently breaks re-picking the sort color."""
    source = inspect.getsource(Viewer)
    assert "aoiSortComboBox.activated.connect(self.aoi_controller.on_sort_combo_changed)" in source
    assert "aoiSortComboBox.currentTextChanged" not in source
    assert "aoiSortComboBox.currentIndexChanged" not in source


def test_choosing_a_sort_reorders_the_list(sort_viewer):
    viewer = _loaded(sort_viewer)
    assert viewer.list_order() == [0, 1, 2]

    viewer.choose_sort("area_asc")

    assert viewer.aoi_controller.sort_method == "area_asc"
    assert viewer.list_order() == [1, 2, 0]


def test_refreshing_the_combo_does_not_re_run_the_sort(sort_viewer):
    """Rebuilding the dropdown is programmatic and must not act like a choice."""
    viewer = _loaded(sort_viewer)
    viewer.choose_sort("area_asc")
    viewer.aoi_controller.set_sort_method = MagicMock()

    viewer.aoi_controller.refresh_sort_combo()

    viewer.aoi_controller.set_sort_method.assert_not_called()
    assert viewer.aoiSortComboBox.currentData() == "area_asc"


def test_choosing_the_active_sort_again_does_not_rebuild_the_list(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.choose_sort("area_asc")
    viewer.aoi_controller.set_sort_method = MagicMock()

    viewer.choose_sort("area_asc")

    viewer.aoi_controller.set_sort_method.assert_not_called()


# ---------------------------------------------------------------------------
# Color sort and its picker
# ---------------------------------------------------------------------------

def test_color_sort_orders_by_distance_to_the_picked_hue(sort_viewer):
    viewer = _loaded(sort_viewer)

    with patch(GET_COLOR, side_effect=_picker(240)):
        viewer.choose_sort("color")

    assert viewer.aoi_controller.sort_method == "color"
    assert viewer.aoi_controller.sort_color_hue == 240
    assert viewer.list_order() == [2, 1, 0]   # hues 240, 120, 10


def test_choosing_color_again_reopens_the_picker_on_the_active_color(sort_viewer):
    """Re-selecting the Color entry is the only way to change the target color."""
    viewer = _loaded(sort_viewer)
    picker = _picker(120, 10)

    with patch(GET_COLOR, side_effect=picker):
        viewer.choose_sort("color")
        assert viewer.list_order()[0] == 1          # hue 120 first
        viewer.choose_sort("color")

    assert len(picker.initial) == 2
    assert picker.initial[1].hsvHue() == 120        # opens on the color in use
    assert viewer.aoi_controller.sort_color_hue == 10
    assert viewer.list_order()[0] == 0              # hue 10 first


def test_picker_reopens_on_the_last_color_after_using_another_sort(sort_viewer):
    viewer = _loaded(sort_viewer)
    picker = _picker(120, 120)

    with patch(GET_COLOR, side_effect=picker):
        viewer.choose_sort("color")
        viewer.choose_sort("area_asc")
        viewer.choose_sort("color")

    assert picker.initial[1].hsvHue() == 120


def test_cancelling_the_picker_keeps_the_active_sort_without_re_sorting(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.choose_sort("area_asc")
    order_before = viewer.list_order()
    set_sort = MagicMock(wraps=viewer.aoi_controller.set_sort_method)
    viewer.aoi_controller.set_sort_method = set_sort

    with patch(GET_COLOR, side_effect=_picker(None)):
        viewer.choose_sort("color")

    set_sort.assert_not_called()
    assert viewer.aoi_controller.sort_method == "area_asc"
    assert viewer.aoiSortComboBox.currentData() == "area_asc"
    assert viewer.list_order() == order_before


def test_cancelling_a_re_pick_keeps_the_current_target_color(sort_viewer):
    viewer = _loaded(sort_viewer)

    with patch(GET_COLOR, side_effect=_picker(240, None)):
        viewer.choose_sort("color")
        viewer.choose_sort("color")

    assert viewer.aoi_controller.sort_method == "color"
    assert viewer.aoi_controller.sort_color_hue == 240
    assert viewer.aoiSortComboBox.currentData() == "color"


def test_picking_a_color_without_hue_is_rejected_with_a_message(sort_viewer):
    """White/gray/black have no hue; they must not silently sort by red."""
    viewer = _loaded(sort_viewer)
    viewer.choose_sort("area_asc")

    with patch(GET_COLOR, return_value=QColor(128, 128, 128)):
        viewer.choose_sort("color")

    assert viewer.aoi_controller.sort_method == "area_asc"
    assert viewer.aoi_controller.sort_color_hue is None
    assert viewer.aoiSortComboBox.currentData() == "area_asc"
    viewer.status_controller.show_toast.assert_called_once()
    assert "no hue" in viewer.status_controller.show_toast.call_args[0][0]


def test_picker_opens_on_the_analysis_color_stored_as_text(sort_viewer):
    """XmlService hands every option back as a string."""
    viewer = _loaded(sort_viewer, options={"selected_color": "(0, 0, 255)"})
    picker = _picker(None)

    with patch(GET_COLOR, side_effect=picker):
        viewer.choose_sort("color")

    assert picker.initial[0].hsvHue() == 240


@pytest.mark.parametrize("options", [
    {},
    {"selected_color": "None"},
    {"selected_color": "(255, 255, 255)"},
])
def test_picker_never_opens_on_a_color_without_hue(sort_viewer, options):
    """Accepting the dialog's default must sort by the color it displayed."""
    viewer = _loaded(sort_viewer, options=options)
    picker = _picker(None)

    with patch(GET_COLOR, side_effect=picker):
        viewer.choose_sort("color")

    assert picker.initial[0].hsvHue() == 0
    assert picker.initial[0].hsvSaturation() == 255


@pytest.mark.parametrize("selected_color, expected", [
    ((255, 0, 0), 0),
    ("(0, 255, 0)", 120),
    ("[0, 0, 255]", 240),
    ((0.0, 1.0, 0.0), 120),            # 0-1 channel range
    (QColor(0, 0, 255), 240),
    ((128, 128, 128), None),           # gray: no hue
    (QColor(255, 255, 255), None),
    ("None", None),
    ("not a color", None),
    ("", None),
    (None, None),
])
def test_reference_hue_from_settings(selected_color, expected):
    parent = MagicMock()
    parent.images = []
    parent.is_thermal = False
    parent.settings = {"options": {"selected_color": selected_color}}
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        controller = AOIController(parent)

    assert controller._get_reference_hue_from_settings() == expected


def test_reference_hue_tolerates_missing_settings():
    parent = MagicMock()
    parent.images = []
    parent.settings = None
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        controller = AOIController(parent)

    assert controller._get_reference_hue_from_settings() is None


# ---------------------------------------------------------------------------
# Options that cannot do anything are disabled, with the reason
# ---------------------------------------------------------------------------

def _item(viewer, method):
    return viewer.aoiSortComboBox.model().item(viewer.combo_index(method))


def test_confidence_sort_disabled_when_no_aoi_has_a_score(sort_viewer):
    images = [{"path": "a.jpg", "name": "a.jpg",
               "areas_of_interest": [make_aoi(area=3), make_aoi(area=1)]}]
    viewer = _loaded(sort_viewer, images)

    for method in ("confidence_asc", "confidence_desc"):
        assert not _item(viewer, method).isEnabled()
        assert "no confidence scores" in _item(viewer, method).toolTip()
    assert _item(viewer, "area_asc").isEnabled()


def test_confidence_sort_enabled_when_any_aoi_in_the_dataset_has_a_score(sort_viewer):
    images = [
        {"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [make_aoi()]},
        {"path": "b.jpg", "name": "b.jpg", "areas_of_interest": [make_aoi(confidence=0.0)]},
    ]
    viewer = _loaded(sort_viewer, images)

    assert _item(viewer, "confidence_asc").isEnabled()
    assert _item(viewer, "confidence_desc").isEnabled()


def test_temperature_sort_needs_a_thermal_dataset_with_temperatures(sort_viewer):
    visible = _loaded(sort_viewer)
    assert not _item(visible, "temperature_asc").isEnabled()
    assert not _item(visible, "temperature_desc").isEnabled()

    thermal_images = [{"path": "t.jpg", "name": "t.jpg",
                       "areas_of_interest": [make_aoi(temperature=31.5)]}]
    thermal = _loaded(sort_viewer, thermal_images, is_thermal=True)
    assert _item(thermal, "temperature_asc").isEnabled()
    assert _item(thermal, "temperature_desc").isEnabled()


def test_color_sort_disabled_for_thermal_datasets(sort_viewer):
    thermal_images = [{"path": "t.jpg", "name": "t.jpg",
                       "areas_of_interest": [make_aoi(temperature=31.5)]}]
    viewer = _loaded(sort_viewer, thermal_images, is_thermal=True)

    assert not _item(viewer, "color").isEnabled()
    assert "thermal" in _item(viewer, "color").toolTip()
    assert _item(_loaded(sort_viewer), "color").isEnabled()


def test_missing_confidence_sorts_last_in_the_list_both_ways(sort_viewer):
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
        make_aoi(number=1),
        make_aoi(number=2, confidence=90.0),
        make_aoi(number=3, confidence=10.0),
    ]}]
    viewer = _loaded(sort_viewer, images)

    viewer.choose_sort("confidence_asc")
    assert viewer.list_order() == [2, 1, 0]
    viewer.choose_sort("confidence_desc")
    assert viewer.list_order() == [1, 2, 0]


def test_unknown_sort_method_is_logged_and_leaves_the_order_alone(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.aoi_controller.logger = MagicMock()
    viewer.aoi_controller.sort_method = "size"

    result = viewer.aoi_controller.sort_aois_with_indices(viewer.images[0]["areas_of_interest"])

    assert [index for index, _ in result] == [0, 1, 2]
    message = viewer.aoi_controller.logger.error.call_args[0][0]
    assert "'size'" in message


# ---------------------------------------------------------------------------
# The selected AOI survives a re-sort
# ---------------------------------------------------------------------------

def test_selected_aoi_stays_highlighted_after_sorting(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.aoi_controller.select_aoi(0, 0)

    viewer.choose_sort("area_asc")       # AOI 0 moves from first to last

    containers = viewer.aoi_controller.ui_component.aoi_containers
    highlighted = [c.property("aoi_index") for c in containers if _is_highlighted(c)]
    assert highlighted == [0]
    assert viewer.aoi_controller.selected_aoi_index == 0


def test_sorting_scrolls_the_selected_aoi_back_into_view(sort_viewer):
    viewer = _loaded(sort_viewer, _many_aois(40))
    viewer.aoi_controller.select_aoi(0, 0)
    ui = viewer.aoi_controller.ui_component
    ui.scroll_to_aoi = MagicMock(wraps=ui.scroll_to_aoi)

    viewer.choose_sort("area_asc")       # largest AOI (index 0) goes to the bottom

    ui.scroll_to_aoi.assert_called_once_with(39)
    item = viewer.aoiListWidget.item(39)
    assert viewer.aoiListWidget.viewport().rect().intersects(viewer.aoiListWidget.visualItemRect(item))


def test_sorting_with_nothing_selected_returns_to_the_top(sort_viewer):
    viewer = _loaded(sort_viewer, _many_aois(40))
    scroll_bar = viewer.aoiListWidget.verticalScrollBar()
    scroll_bar.setValue(scroll_bar.maximum())
    assert scroll_bar.value() > 0

    viewer.choose_sort("area_asc")

    assert scroll_bar.value() == 0


def test_flag_toggle_keeps_the_scroll_position(sort_viewer):
    """A refresh that does not change the order must not move the list."""
    viewer = _loaded(sort_viewer, _many_aois(40))
    scroll_bar = viewer.aoiListWidget.verticalScrollBar()
    scroll_bar.setValue(scroll_bar.maximum() // 2)
    position = scroll_bar.value()
    assert position > 0

    viewer.aoi_controller.toggle_aoi_flag_by_index(3)

    assert scroll_bar.value() == position


def test_reveal_waits_for_a_batched_list_to_finish_loading(sort_viewer):
    """Lists over 100 AOIs load in batches behind a progress row; rows only
    line up with visible indices once that row is gone."""
    viewer = _loaded(sort_viewer, _many_aois(130))
    ui = viewer.aoi_controller.ui_component
    while ui.batch_loading_state is not None:        # finish the initial load
        ui._process_next_batch()
    viewer.aoi_controller.select_aoi(0, 0)
    ui.scroll_to_aoi = MagicMock(wraps=ui.scroll_to_aoi)

    viewer.choose_sort("area_asc")

    assert ui.batch_loading_state is not None
    ui.scroll_to_aoi.assert_not_called()

    while ui.batch_loading_state is not None:
        ui._process_next_batch()

    ui.scroll_to_aoi.assert_called_once_with(129)
    assert viewer.aoiListWidget.count() == 130      # progress row removed first
    assert _is_highlighted(ui.aoi_containers[129])


def test_reveal_works_after_an_interrupted_batch_load(sort_viewer):
    """Leaving a large image mid-load must not leave batch state behind that
    swallows the next reveal on a small (unbatched) list."""
    images = _many_aois(130) + [{"path": "b.jpg", "name": "b.jpg", "areas_of_interest": [
        make_aoi(area=30, number=201, hue=10),
        make_aoi(area=10, number=202, hue=120),
        make_aoi(area=20, number=203, hue=240),
    ]}]
    viewer = _loaded(sort_viewer, images)
    ui = viewer.aoi_controller.ui_component
    assert ui.batch_loading_state is not None          # image 0 still loading

    viewer.go_to_image(1)                              # small list, loads at once
    assert ui.batch_loading_state is None
    viewer.aoi_controller.select_aoi(0, 0)
    ui.scroll_to_aoi = MagicMock(wraps=ui.scroll_to_aoi)

    viewer.choose_sort("area_asc")

    ui.scroll_to_aoi.assert_called_once_with(2)


# ---------------------------------------------------------------------------
# Delete icon
# ---------------------------------------------------------------------------

def _has_delete_icon(container):
    from PySide6.QtWidgets import QLabel
    return any(label.toolTip() == "Delete this AOI" for label in container.findChildren(QLabel))


def test_delete_icon_only_on_reviewer_drawn_aois(sort_viewer):
    """A detection over 100 px reloads from XML without detected_pixels; it
    must not be offered for deletion like a hand-drawn AOI."""
    images = [{"path": "a.jpg", "name": "a.jpg", "areas_of_interest": [
        make_aoi(number=1, area=500, contour=[[0, 0], [30, 0], [30, 30]]),     # large detection
        make_aoi(number=2, area=40, contour=[[0, 0], [5, 0], [5, 5]],
                 detected_pixels=[(1, 1), (2, 2)]),                           # small detection
        make_aoi(number=3, user_created=True),                                 # drawn
        make_aoi(number=4),                                                    # drawn, legacy file
    ]}]
    viewer = _loaded(sort_viewer, images)

    containers = viewer.aoi_controller.ui_component.aoi_containers
    assert [_has_delete_icon(c) for c in containers] == [False, False, True, True]


# ---------------------------------------------------------------------------
# Selection belongs to the image it was made on
# ---------------------------------------------------------------------------

def test_selection_is_cleared_when_another_image_loads(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.aoi_controller.select_aoi(1, 1)

    viewer.go_to_image(1)

    assert viewer.aoi_controller.selected_aoi_index == -1
    assert viewer.aoi_controller.get_selected_aoi() is None
    assert not any(_is_highlighted(c) for c in viewer.aoi_controller.ui_component.aoi_containers)


def test_flag_shortcut_after_changing_image_does_not_flag_a_stale_index(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.aoi_controller.select_aoi(1, 1)
    viewer.go_to_image(1)

    viewer.aoi_controller.toggle_aoi_flag()

    assert viewer.aoi_controller.flagged_aois == {}


def test_selection_survives_a_reload_of_the_same_image(sort_viewer):
    viewer = _loaded(sort_viewer)
    viewer.aoi_controller.select_aoi(1, 1)

    viewer._load_image()

    assert viewer.aoi_controller.selected_aoi_index == 1
    containers = viewer.aoi_controller.ui_component.aoi_containers
    assert [c.property("aoi_index") for c in containers if _is_highlighted(c)] == [1]


def test_reset_selection_reports_whether_it_cleared_anything(sort_viewer):
    viewer = _loaded(sort_viewer)
    controller = viewer.aoi_controller

    assert controller.reset_selection_if_image_changed() is False   # nothing selected
    controller.select_aoi(2, 2)
    assert controller.reset_selection_if_image_changed() is False   # same image
    viewer.current_image = 1
    assert controller.reset_selection_if_image_changed() is True
    assert controller.selected_aoi_index == -1


# ---------------------------------------------------------------------------
# Wheel and keyboard focus
# ---------------------------------------------------------------------------

def _wheel(widget, delta=-120):
    center = QPointF(widget.rect().center())
    event = QWheelEvent(center, QPointF(widget.mapToGlobal(widget.rect().center())),
                        QPoint(0, 0), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)


def test_mouse_wheel_over_the_sort_box_does_not_change_the_sort(sort_viewer):
    viewer = _loaded(sort_viewer)
    handler = MagicMock()
    viewer.aoiSortComboBox.activated.connect(handler)

    with patch(GET_COLOR, side_effect=AssertionError("picker must not open")):
        for _ in range(8):
            _wheel(viewer.aoiSortComboBox)

    assert viewer.aoiSortComboBox.currentIndex() == 0
    assert viewer.aoi_controller.sort_method is None
    handler.assert_not_called()


def test_focus_returns_to_the_image_after_choosing_a_sort(sort_viewer):
    """Left on the dropdown, focus feeds viewer shortcuts to its type-ahead."""
    viewer = _loaded(sort_viewer)

    viewer.choose_sort("area_asc")

    viewer.main_image.setFocus.assert_called_once_with()


def test_focus_returns_to_the_image_after_cancelling_the_picker(sort_viewer):
    viewer = _loaded(sort_viewer)

    with patch(GET_COLOR, side_effect=_picker(None)):
        viewer.choose_sort("color")

    viewer.main_image.setFocus.assert_called_once_with()


def test_focus_returns_to_the_gallery_in_gallery_mode(sort_viewer):
    viewer = _loaded(sort_viewer, gallery=True)
    gallery_view = viewer.gallery_controller.ui_component.gallery_view
    gallery_view.setFocus = MagicMock()

    viewer.choose_sort("area_asc")

    gallery_view.setFocus.assert_called_once_with()
    viewer.main_image.setFocus.assert_not_called()


# ---------------------------------------------------------------------------
# Sort state reaches the gallery
# ---------------------------------------------------------------------------

def test_sort_choice_is_passed_to_the_gallery(sort_viewer):
    viewer = _loaded(sort_viewer)

    with patch(GET_COLOR, side_effect=_picker(200)):
        viewer.choose_sort("color")

    assert viewer.gallery_controller.sort_method == "color"
    assert viewer.gallery_controller.sort_color_hue == 200
