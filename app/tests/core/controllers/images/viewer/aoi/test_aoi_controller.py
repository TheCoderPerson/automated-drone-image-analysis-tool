"""Unit tests for AOIController — focused on pure business logic."""

import numpy as np
import pytest
from unittest.mock import MagicMock, patch


def _mock_parent(is_thermal=False, images=None):
    parent = MagicMock()
    parent.is_thermal = is_thermal
    parent.images = images or []
    parent.current_image = 0
    parent.temperature_unit = "C"
    parent.gallery_mode = False
    return parent


@pytest.fixture
def controller():
    """AOIController with UI component mocked."""
    with patch(
        "core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"
    ):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        return AOIController(_mock_parent())


def _aoi(center=(50, 50), radius=10, area=100, **extra):
    a = {"center": center, "radius": radius, "area": area}
    a.update(extra)
    return a


# ---------------------------------------------------------------------------
# calculate_hue_distance
# ---------------------------------------------------------------------------

def test_hue_distance_same(controller):
    assert controller.calculate_hue_distance(90, 90) == 0


def test_hue_distance_simple(controller):
    assert controller.calculate_hue_distance(10, 30) == 20


def test_hue_distance_wraparound(controller):
    # 350° to 10° is 20° the short way
    assert controller.calculate_hue_distance(350, 10) == 20


def test_hue_distance_maximum_is_180(controller):
    assert controller.calculate_hue_distance(0, 180) == 180


# ---------------------------------------------------------------------------
# invalidate_aoi_service_cache
# ---------------------------------------------------------------------------

def test_invalidate_aoi_service_cache_forces_rebuild(controller):
    """After invalidation the next access must construct a fresh AOIService,
    even though the image index is unchanged (a mid-session XMP restamp
    changes the pose without changing the index)."""
    stale = MagicMock(name="stale")
    controller.parent.images = [{"path": "img.jpg"}]
    controller._cached_aoi_service = stale
    controller._cached_image_index = 0

    controller.invalidate_aoi_service_cache()

    fresh = MagicMock(name="fresh")
    with patch(
        "core.controllers.images.viewer.aoi.AOIController.AOIService",
        return_value=fresh,
    ):
        assert controller.get_aoi_service() is fresh


# ---------------------------------------------------------------------------
# initialize_from_xml
# ---------------------------------------------------------------------------

def test_initialize_from_xml_empty(controller):
    controller.initialize_from_xml([])
    assert controller.flagged_aois == {}


def test_initialize_from_xml_reads_flags(controller):
    images = [
        {"areas_of_interest": [
            {"flagged": True, "center": (10, 10)},
            {"flagged": False, "center": (20, 20)},
        ]},
        {"areas_of_interest": [
            {"flagged": True, "center": (30, 30)},
        ]},
    ]
    controller.initialize_from_xml(images)
    assert controller.flagged_aois == {0: {0}, 1: {0}}


def test_initialize_from_xml_none_images(controller):
    controller.initialize_from_xml(None)
    assert controller.flagged_aois == {}


# ---------------------------------------------------------------------------
# find_aoi_at_position
# ---------------------------------------------------------------------------

def test_find_aoi_negative_coords(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    assert controller.find_aoi_at_position(-1, 5) == (-1, -1)
    assert controller.find_aoi_at_position(5, -1) == (-1, -1)


def test_find_aoi_at_center(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(center=(50, 50), radius=10)]}]
    controller.aoi_index_to_visible_index = {0: 0}
    assert controller.find_aoi_at_position(50, 50) == (0, 0)


def test_find_aoi_outside_all_radii(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(center=(10, 10), radius=5)]}]
    assert controller.find_aoi_at_position(200, 200) == (-1, -1)


def test_find_aoi_hidden_returns_visible_minus_one(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(center=(50, 50), radius=10)]}]
    # Don't map visibility: AOI is geometrically there but not in visible list
    controller.aoi_index_to_visible_index = {}
    result = controller.find_aoi_at_position(50, 50)
    assert result == (0, -1)


def test_find_aoi_no_images(controller):
    controller.parent.images = []
    # Access pattern: self.parent.images[0] would IndexError, but check happens first
    controller.parent.current_image = 0
    # Simulate no images attr path
    parent = MagicMock(spec=[])
    controller.parent = parent
    assert controller.find_aoi_at_position(10, 10) == (-1, -1)


# ---------------------------------------------------------------------------
# sort_aois_with_indices
# ---------------------------------------------------------------------------

def test_sort_none_returns_input_order(controller):
    aois = [_aoi(area=30), _aoi(area=10), _aoi(area=20)]
    controller.sort_method = None
    result = controller.sort_aois_with_indices(aois)
    assert [idx for idx, _ in result] == [0, 1, 2]


def test_sort_by_area_asc(controller):
    aois = [_aoi(area=30), _aoi(area=10), _aoi(area=20)]
    controller.sort_method = "area_asc"
    result = controller.sort_aois_with_indices(aois)
    assert [a["area"] for _, a in result] == [10, 20, 30]


def test_sort_by_area_desc(controller):
    aois = [_aoi(area=30), _aoi(area=10), _aoi(area=20)]
    controller.sort_method = "area_desc"
    result = controller.sort_aois_with_indices(aois)
    assert [a["area"] for _, a in result] == [30, 20, 10]


def test_sort_by_confidence_asc(controller):
    aois = [_aoi(confidence=0.5), _aoi(confidence=0.9), _aoi(confidence=0.1)]
    controller.sort_method = "confidence_asc"
    result = controller.sort_aois_with_indices(aois)
    assert [a["confidence"] for _, a in result] == [0.1, 0.5, 0.9]


@pytest.mark.parametrize("method, expected", [
    ("confidence_asc", [0.2, 0.5, None]),
    ("confidence_desc", [0.5, 0.2, None]),
])
def test_sort_by_confidence_puts_missing_last(controller, method, expected):
    # An AOI without a confidence is not a "lowest confidence" AOI
    aois = [_aoi(), _aoi(confidence=0.5), _aoi(confidence=0.2)]
    controller.sort_method = method
    result = controller.sort_aois_with_indices(aois)
    assert [a.get("confidence") for _, a in result] == expected


def test_sort_by_x(controller):
    aois = [_aoi(center=(50, 0)), _aoi(center=(10, 0)), _aoi(center=(30, 0))]
    controller.sort_method = "x"
    result = controller.sort_aois_with_indices(aois)
    assert [a["center"][0] for _, a in result] == [10, 30, 50]


def test_sort_by_y(controller):
    aois = [_aoi(center=(0, 50)), _aoi(center=(0, 10)), _aoi(center=(0, 30))]
    controller.sort_method = "y"
    result = controller.sort_aois_with_indices(aois)
    assert [a["center"][1] for _, a in result] == [10, 30, 50]


def test_sort_by_temperature_asc(controller):
    aois = [_aoi(temperature=20.0), _aoi(temperature=None), _aoi(temperature=10.0)]
    controller.sort_method = "temperature_asc"
    result = controller.sort_aois_with_indices(aois)
    # None goes last
    temps = [a.get("temperature") for _, a in result]
    assert temps[0] == 10.0
    assert temps[1] == 20.0
    assert temps[2] is None


def test_sort_by_temperature_desc(controller):
    aois = [_aoi(temperature=20.0), _aoi(temperature=None), _aoi(temperature=10.0)]
    controller.sort_method = "temperature_desc"
    result = controller.sort_aois_with_indices(aois)
    temps = [a.get("temperature") for _, a in result]
    assert temps[0] == 20.0
    assert temps[-1] is None


@pytest.mark.parametrize("method, expected", [
    ("temperature_asc", [10.0, 20.0, 30.0]),
    ("temperature_desc", [30.0, 20.0, 10.0]),
])
def test_sort_by_temperature_nan_goes_last_and_keeps_order(controller, method, expected):
    aois = [_aoi(temperature=30.0), _aoi(temperature=float("nan")), _aoi(temperature=10.0), _aoi(temperature=20.0)]
    controller.sort_method = method
    temps = [a.get("temperature") for _, a in controller.sort_aois_with_indices(aois)]
    assert temps[:3] == expected
    assert temps[3] != temps[3]  # NaN


def test_sort_by_similarity_groups_follows_ranks(controller):
    from core.services.image.AOISimilarityGroupingService import aoi_sort_key
    controller.parent.images = [{"path": "a.jpg"}]
    aois = [_aoi(center=(1, 1)), _aoi(center=(2, 2)), _aoi(center=(3, 3)), _aoi(center=(4, 4))]
    controller.similarity_sort_ranks = {
        aoi_sort_key("a.jpg", aois[2]): 0,
        aoi_sort_key("a.jpg", aois[0]): 5,
    }
    controller.sort_method = "similarity_groups"
    result = controller.sort_aois_with_indices(aois)
    # Ranked first, then AOIs added after the grouping ran, in their usual order
    assert [idx for idx, _ in result] == [2, 0, 1, 3]


# ---------------------------------------------------------------------------
# "Similar & Nearby" sort selection
# ---------------------------------------------------------------------------

def _sort_combo(controller, current='area_desc'):
    """A real combo with the controller's options, parked on *current*."""
    from PySide6.QtWidgets import QComboBox
    combo = QComboBox()
    controller.parent.aoiSortComboBox = combo
    controller._initialize_sort_combo()
    controller.sort_method = current
    controller._update_combo_selection()
    return combo


def test_sort_combo_offers_similarity_groups(controller, qapp):
    combo = _sort_combo(controller)
    assert combo.findData('similarity_groups') >= 0


def test_update_combo_selection_does_not_re_run_a_sort(controller, qapp):
    combo = _sort_combo(controller, current='area_desc')
    fired = []
    combo.currentTextChanged.connect(fired.append)
    controller.sort_method = 'color'
    controller._update_combo_selection()
    assert combo.currentData() == 'color'
    assert fired == []  # would otherwise re-open the color picker


def _pick_similarity(controller, combo, dialog_result, started=True):
    dialog = MagicMock()
    dialog.exec.return_value = dialog_result
    dialog.get_max_distance_m.return_value = 25.0
    dialog.get_min_similarity.return_value = 80
    controller.parent.similarity_controller.sort_by_similarity_groups.return_value = started
    with patch("core.controllers.images.viewer.aoi.AOIController.AOISimilaritySortDialog",
               return_value=dialog):
        combo.setCurrentIndex(combo.findData('similarity_groups'))
        controller.on_sort_combo_changed(combo.currentText())


def test_similarity_groups_starts_grouping_with_dialog_values(controller, qapp):
    combo = _sort_combo(controller)
    _pick_similarity(controller, combo, dialog_result=True)
    controller.parent.similarity_controller.sort_by_similarity_groups.assert_called_once_with(25.0, 80)
    # Not applied until the grouping finishes
    assert controller.sort_method == 'area_desc'
    assert combo.currentData() == 'similarity_groups'


def test_similarity_groups_dialog_cancel_restores_combo(controller, qapp):
    combo = _sort_combo(controller)
    _pick_similarity(controller, combo, dialog_result=False)
    controller.parent.similarity_controller.sort_by_similarity_groups.assert_not_called()
    assert combo.currentData() == 'area_desc'


def test_similarity_groups_not_started_restores_combo(controller, qapp):
    combo = _sort_combo(controller)
    _pick_similarity(controller, combo, dialog_result=True, started=False)
    assert combo.currentData() == 'area_desc'


def test_apply_similarity_groups_sets_sort_and_syncs_gallery(controller, qapp):
    combo = _sort_combo(controller)
    result = MagicMock(ranks={("a.jpg", 1, 1): 0})
    controller.apply_similarity_groups(result)
    assert controller.sort_method == 'similarity_groups'
    assert controller.similarity_sort_ranks == {("a.jpg", 1, 1): 0}
    assert combo.currentData() == 'similarity_groups'
    controller.parent.gallery_controller.set_sort_method.assert_called_with('similarity_groups', None)


def test_re_picking_applied_similarity_groups_re_runs(controller, qapp):
    combo = _sort_combo(controller, current='similarity_groups')
    with patch.object(controller, '_start_similarity_group_sort') as start:
        controller.on_sort_combo_activated(combo.findData('similarity_groups'))
        start.assert_called_once()


def test_activation_ignored_when_similarity_groups_not_applied(controller, qapp):
    combo = _sort_combo(controller, current='area_desc')
    with patch.object(controller, '_start_similarity_group_sort') as start:
        controller.on_sort_combo_activated(combo.findData('similarity_groups'))
        controller.on_sort_combo_activated(combo.findData('area_desc'))
        start.assert_not_called()


def test_update_combo_selection_forgets_a_pending_activation(controller, qapp):
    _sort_combo(controller, current='area_desc')
    controller._sort_activation_index = 7
    controller._update_combo_selection()
    assert controller._sort_activation_index is None


# ---------------------------------------------------------------------------
# Sort combo driven the way the user drives it (signals wired as in Viewer)
# ---------------------------------------------------------------------------

@pytest.fixture
def wired_combo(controller, qtbot):
    """A shown sort combo wired to the controller exactly as Viewer wires it."""
    from PySide6.QtWidgets import QComboBox, QWidget
    hosts = []  # qtbot holds widgets weakly; keep each host alive for the test

    def make(current='area_desc', color_hue=None):
        host = QWidget()
        hosts.append(host)
        qtbot.addWidget(host)
        combo = QComboBox(host)
        controller.parent.aoiSortComboBox = combo
        controller._initialize_sort_combo()
        controller.sort_method = current
        controller.sort_color_hue = color_hue
        controller._update_combo_selection()
        combo.currentTextChanged.connect(controller.on_sort_combo_changed)
        combo.activated.connect(controller.on_sort_combo_activated)
        host.show()
        qtbot.waitExposed(host)
        return combo
    return make


def _choose(qtbot, combo, data):
    """Click the item holding *data* in the open popup, as a user does."""
    from PySide6.QtCore import Qt
    combo.showPopup()
    view = combo.view()
    qtbot.waitUntil(view.isVisible)
    rect = view.visualRect(combo.model().index(combo.findData(data), 0))
    qtbot.mouseClick(view.viewport(), Qt.LeftButton, pos=rect.center())
    qtbot.waitUntil(lambda: not view.isVisible())


def test_choosing_color_opens_the_picker_once(controller, wired_combo, qtbot):
    combo = wired_combo('area_desc')
    with patch.object(controller, '_show_color_picker_for_sort', return_value=120) as picker:
        _choose(qtbot, combo, 'color')
    assert picker.call_count == 1
    assert (controller.sort_method, controller.sort_color_hue) == ('color', 120)


def test_re_choosing_color_reopens_the_picker(controller, wired_combo, qtbot):
    combo = wired_combo('color', color_hue=30)
    with patch.object(controller, '_show_color_picker_for_sort', return_value=200) as picker:
        _choose(qtbot, combo, 'color')
    assert picker.call_count == 1
    assert (controller.sort_method, controller.sort_color_hue) == ('color', 200)
    controller.parent.gallery_controller.set_sort_method.assert_called_with('color', 200)


def test_cancelling_a_color_re_pick_keeps_the_target(controller, wired_combo, qtbot):
    combo = wired_combo('color', color_hue=30)
    with patch.object(controller, '_show_color_picker_for_sort', return_value=None) as picker:
        _choose(qtbot, combo, 'color')
    assert picker.call_count == 1
    assert (controller.sort_method, controller.sort_color_hue) == ('color', 30)
    assert combo.currentData() == 'color'


def test_cancelled_color_pick_does_not_reopen_similarity_settings(controller, wired_combo, qtbot):
    # Cancelling restores "Similar & Nearby" in the combo; the activation Qt
    # then reports for that item is not a re-pick.
    combo = wired_combo('similarity_groups')
    with patch.object(controller, '_show_color_picker_for_sort', return_value=None), \
            patch.object(controller, '_start_similarity_group_sort') as start:
        _choose(qtbot, combo, 'color')
    start.assert_not_called()
    assert controller.sort_method == 'similarity_groups'
    assert combo.currentData() == 'similarity_groups'


def test_re_choosing_similarity_groups_reopens_its_settings(controller, wired_combo, qtbot):
    combo = wired_combo('similarity_groups')
    with patch.object(controller, '_start_similarity_group_sort') as start:
        _choose(qtbot, combo, 'similarity_groups')
    start.assert_called_once()


def test_wheel_over_the_closed_sort_combo_leaves_the_sort(controller, wired_combo, qtbot):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    combo = wired_combo('area_desc')
    centre = QPointF(combo.rect().center())
    with patch.object(controller, '_show_color_picker_for_sort', return_value=None) as picker, \
            patch.object(controller, '_start_similarity_group_sort') as start:
        for steps in (-1, -1, -1, -1, 1):
            QApplication.sendEvent(combo, QWheelEvent(
                centre, QPointF(combo.mapToGlobal(centre.toPoint())), QPoint(0, 0), QPoint(0, 120 * steps),
                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
    assert controller.sort_method == 'area_desc'
    picker.assert_not_called()
    start.assert_not_called()


def test_sort_combo_does_not_keep_keyboard_focus_after_a_click(controller, wired_combo, qtbot):
    from PySide6.QtCore import Qt
    combo = wired_combo('area_desc')
    qtbot.mouseClick(combo, Qt.LeftButton)
    combo.hidePopup()
    assert not combo.hasFocus()  # the viewer's single-key shortcuts keep working
    assert combo.focusPolicy() == Qt.TabFocus


def test_refreshing_the_combo_keeps_the_applied_sort(controller, wired_combo, qtbot):
    combo = wired_combo('confidence_desc')
    controller.parent.gallery_controller.set_sort_method.reset_mock()
    controller.refresh_sort_combo()
    assert controller.sort_method == 'confidence_desc'
    assert combo.currentData() == 'confidence_desc'
    controller.parent.gallery_controller.set_sort_method.assert_not_called()


def test_sort_labels_are_translated(controller, qapp):
    with patch.object(type(controller), 'tr', lambda self, text: f"<{text}>"):
        combo = _sort_combo(controller)
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert len(texts) == 11
    assert all(text.startswith("<") and text.endswith(">") for text in texts)


def _thermal_images():
    return [{"path": "t.jpg", "areas_of_interest": [_aoi(temperature=31.5)]}]


def test_color_sort_disabled_for_thermal(controller, qapp):
    controller.parent.is_thermal = True
    controller.parent.images = _thermal_images()
    combo = _sort_combo(controller)
    model = combo.model()
    color_item = model.item(combo.findData('color'))
    assert not color_item.isEnabled()
    assert "thermal" in color_item.toolTip()
    assert model.item(combo.findData('temperature_asc')).isEnabled()


def test_color_sort_enabled_and_temperature_disabled_for_rgb(controller, qapp):
    combo = _sort_combo(controller)
    model = combo.model()
    assert model.item(combo.findData('color')).isEnabled()
    assert not model.item(combo.findData('temperature_desc')).isEnabled()


def test_color_selected_on_thermal_reverts_without_a_picker(controller, qapp):
    controller.parent.is_thermal = True
    controller.parent.images = _thermal_images()
    combo = _sort_combo(controller, current='temperature_desc')
    with patch.object(controller, '_show_color_picker_for_sort') as picker:
        combo.setCurrentIndex(combo.findData('color'))
        controller.on_sort_combo_changed(combo.currentText())
        controller._repick_color_sort()
    picker.assert_not_called()
    assert controller.sort_method == 'temperature_desc'
    assert combo.currentData() == 'temperature_desc'


@pytest.mark.parametrize("rgb", [(255, 255, 255), (128, 128, 128), (0, 0, 0)])
def test_achromatic_target_color_is_refused(controller, qapp, rgb):
    from PySide6.QtGui import QColor
    from core.controllers.images.viewer.aoi import AOIController as module
    with patch.object(module.QColorDialog, 'getColor', return_value=QColor(*rgb)):
        assert controller._show_color_picker_for_sort() is None
    message = controller.parent.status_controller.show_toast.call_args[0][0]
    assert "no hue" in message


def test_chromatic_target_color_gives_its_hue(controller, qapp):
    from PySide6.QtGui import QColor
    from core.controllers.images.viewer.aoi import AOIController as module
    with patch.object(module.QColorDialog, 'getColor', return_value=QColor(0, 255, 0)):
        assert controller._show_color_picker_for_sort() == 120
    controller.parent.status_controller.show_toast.assert_not_called()


def test_cancelled_color_dialog_gives_none_quietly(controller, qapp):
    from PySide6.QtGui import QColor
    from core.controllers.images.viewer.aoi import AOIController as module
    with patch.object(module.QColorDialog, 'getColor', return_value=QColor()):
        assert controller._show_color_picker_for_sort() is None
    controller.parent.status_controller.show_toast.assert_not_called()


# ---------------------------------------------------------------------------
# filter_aois_with_indices
# ---------------------------------------------------------------------------

def test_filter_flagged_only_includes_flagged(controller):
    aois = [_aoi() for _ in range(3)]
    aois_with_indices = list(enumerate(aois))
    controller.filter_flagged_only = True
    controller.flagged_aois = {0: {1}}  # only index 1 flagged

    result = controller.filter_aois_with_indices(aois_with_indices, img_idx=0)
    assert len(result) == 1
    assert result[0][0] == 1


def test_filter_no_filters_returns_all(controller):
    aois = [_aoi() for _ in range(3)]
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert len(result) == 3


def test_filter_by_area_min(controller):
    aois = [_aoi(area=5), _aoi(area=50), _aoi(area=500)]
    controller.filter_area_min = 10
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert [a["area"] for _, a in result] == [50, 500]


def test_filter_by_area_max(controller):
    aois = [_aoi(area=5), _aoi(area=50), _aoi(area=500)]
    controller.filter_area_max = 100
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert [a["area"] for _, a in result] == [5, 50]


def test_filter_by_comment_substring(controller):
    aois = [
        _aoi(user_comment="something red"),
        _aoi(user_comment=""),
        _aoi(user_comment="blue thing"),
    ]
    controller.filter_comment_pattern = "red"
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert len(result) == 1


def test_filter_comment_strips_wildcards(controller):
    aois = [_aoi(user_comment="contains crack")]
    controller.filter_comment_pattern = "*crack*"
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert len(result) == 1


def test_filter_by_temperature_range(controller):
    aois = [
        _aoi(temperature=5.0),
        _aoi(temperature=25.0),
        _aoi(temperature=50.0),
        _aoi(),  # no temperature
    ]
    controller.filter_temperature_min = 10.0
    controller.filter_temperature_max = 40.0
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert len(result) == 1
    assert result[0][1]["temperature"] == 25.0


# ---------------------------------------------------------------------------
# calculate_aoi_average_info
# ---------------------------------------------------------------------------

def test_calculate_aoi_average_info_thermal_celsius(controller):
    aoi = _aoi(temperature=25.0)
    info, rgb = controller.calculate_aoi_average_info(
        aoi, is_thermal=True, temperature_data=None, temperature_unit="C"
    )
    assert "25" in info and "°C" in info
    assert rgb is None


def test_calculate_aoi_average_info_thermal_fahrenheit(controller):
    aoi = _aoi(temperature=100.0)  # 100°C = 212°F
    info, rgb = controller.calculate_aoi_average_info(
        aoi, is_thermal=True, temperature_data=None, temperature_unit="F"
    )
    assert "212" in info
    assert "°F" in info


def test_calculate_aoi_average_info_thermal_no_temp(controller):
    aoi = _aoi()
    info, rgb = controller.calculate_aoi_average_info(
        aoi, is_thermal=True, temperature_data=None, temperature_unit="C"
    )
    assert "N/A" in info


def test_calculate_aoi_average_info_prefers_stored_color_info(controller):
    """Reuse the analysis-time color_info (like the gallery) instead of recomputing.

    Regression: the widget recomputed the color live, but detected_pixels are not
    persisted for large AOIs, so the live path sampled the whole circle (background
    included) and produced a hue/swatch that disagreed with the gallery.
    """
    aoi = _aoi(color_info={'rgb': (0, 85, 255), 'hex': '#0055ff', 'hue_degrees': 220.0})

    with patch.object(controller, '_get_aoi_service') as mock_get_service:
        info, rgb = controller.calculate_aoi_average_info(
            aoi, is_thermal=False, temperature_data=None, temperature_unit="C"
        )

    # Stored values are used verbatim; hue is rendered as an integer
    assert info == "Hue: 220° #0055ff"
    assert rgb == (0, 85, 255)
    # Must not trigger the live recompute when cached color_info is present
    mock_get_service.assert_not_called()


def test_calculate_aoi_average_info_falls_back_to_live_color(controller):
    """With no cached color_info, fall back to the live representative-color calc."""
    aoi = _aoi()  # no color_info (e.g. user-created AOI or legacy result file)
    mock_service = MagicMock()
    mock_service.get_aoi_representative_color.return_value = {
        'rgb': (255, 0, 101), 'hex': '#ff0065', 'hue_degrees': 336
    }

    with patch.object(controller, '_get_aoi_service', return_value=mock_service):
        info, rgb = controller.calculate_aoi_average_info(
            aoi, is_thermal=False, temperature_data=None, temperature_unit="C"
        )

    assert info == "Hue: 336° #ff0065"
    assert rgb == (255, 0, 101)
    mock_service.get_aoi_representative_color.assert_called_once_with(aoi)


# ---------------------------------------------------------------------------
# AOI location lookups: which AOIService answers
# ---------------------------------------------------------------------------

_LOCATION_LOOKUPS = {
    'calculate_aoi_gps': lambda c, idx: c.calculate_aoi_gps(0, image_idx=idx),
    'show_aoi_location': lambda c, idx: c.show_aoi_location(0, image_idx=idx),
}


def _location_result():
    from types import SimpleNamespace
    return SimpleNamespace(latitude=30.0, longitude=-97.0, elevation_source='flat',
                           terrain_elevation_m=None, terrain_resolution_m=None)


@pytest.mark.parametrize('lookup', _LOCATION_LOOKUPS.values(), ids=_LOCATION_LOOKUPS.keys())
def test_location_of_an_on_screen_aoi_reuses_the_cached_service(controller, lookup):
    """The image on screen is already decoded; building a fresh AOIService for
    it decoded the frame a second time (~175 ms on the UI thread per click)."""
    controller.parent.images = [{"path": "img.jpg", "areas_of_interest": [_aoi()]}]
    controller.parent.custom_agl_altitude_ft = None
    cached = MagicMock()
    cached.calculate_gps_with_metadata.return_value = _location_result()

    with patch.object(controller, '_get_aoi_service', return_value=cached), \
            patch('core.controllers.images.viewer.aoi.AOIController.AOIService') as fresh:
        lookup(controller, 0)

    fresh.assert_not_called()
    cached.calculate_gps_with_metadata.assert_called_once()


@pytest.mark.parametrize('lookup', _LOCATION_LOOKUPS.values(), ids=_LOCATION_LOOKUPS.keys())
def test_location_of_an_aoi_on_another_image_builds_its_own_service(controller, lookup):
    """Gallery lookups for an image not on screen must not use the cached
    service - it belongs to a different image."""
    controller.parent.images = [{"path": "a.jpg", "areas_of_interest": [_aoi()]},
                                {"path": "b.jpg", "areas_of_interest": [_aoi()]}]
    controller.parent.custom_agl_altitude_ft = None

    with patch.object(controller, '_get_aoi_service') as cached, \
            patch('core.controllers.images.viewer.aoi.AOIController.AOIService') as fresh:
        fresh.return_value.calculate_gps_with_metadata.return_value = _location_result()
        lookup(controller, 1)

    cached.assert_not_called()
    fresh.assert_called_once_with(controller.parent.images[1])
    fresh.return_value.calculate_gps_with_metadata.assert_called_once()


# ---------------------------------------------------------------------------
# _invalidate_mask_cache
# ---------------------------------------------------------------------------

def test_invalidate_mask_cache_clears_all(controller):
    """The controller delegates to MaskFilterService; the cache it clears is
    the service's."""
    service = controller._mask_service
    service._path = "/path"
    service._raw = "fake"
    service._scaled = {(100, 100): np.zeros((100, 100))}

    controller._invalidate_mask_cache()

    assert service._raw is None
    assert service._scaled == {}


# ---------------------------------------------------------------------------
# set_sort_method / set_filters
# ---------------------------------------------------------------------------

def test_set_sort_method_stores_value(controller):
    controller.refresh_aoi_display = MagicMock()
    controller._update_combo_selection = MagicMock()
    controller.set_sort_method("area_asc")
    assert controller.sort_method == "area_asc"


def test_set_sort_method_with_color_hue(controller):
    controller.refresh_aoi_display = MagicMock()
    controller._update_combo_selection = MagicMock()
    controller.set_sort_method("color", color_hue=180)
    assert controller.sort_method == "color"
    assert controller.sort_color_hue == 180


def test_set_filters_updates_fields(controller):
    controller.refresh_aoi_display = MagicMock()
    # Key names match AOIController.set_filters: 'comment_filter',
    # 'color_filter_mode', 'mask_filter_path', 'mask_filter_mode'.
    filters = {
        "flagged_only": True,
        "color_hue": 90,
        "color_range": 10,
        "color_filter_mode": "include",
        "area_min": 5,
        "area_max": 100,
        "comment_filter": "red",
        "temperature_min": 10.0,
        "temperature_max": 50.0,
        "heatmap_mode": "filter",
        "heatmap_threshold": 80,
        "mask_filter_path": "/m.png",
        "mask_filter_mode": "exclude",
    }
    # parent is a MagicMock; gallery_controller.set_filters is auto-mocked
    controller.set_filters(filters)
    assert controller.filter_flagged_only is True
    assert controller.filter_color_hue == 90
    assert controller.filter_area_min == 5
    assert controller.filter_comment_pattern == "red"
    assert controller.filter_temperature_min == 10.0
    assert controller.filter_heatmap_mode == "filter"
    assert controller.filter_mask_path == "/m.png"


# ---------------------------------------------------------------------------
# toggle_aoi_flag_by_index
# ---------------------------------------------------------------------------

def test_toggle_flag_adds_flag_when_unflagged(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.current_image = 0
    controller.parent.gps_map_controller.map_dialog = None  # no dialog to update
    controller.save_flagged_aoi_to_xml = MagicMock()
    controller.flagged_aois = {}

    controller.toggle_aoi_flag_by_index(0)

    assert 0 in controller.flagged_aois.get(0, set())
    controller.save_flagged_aoi_to_xml.assert_called_once()


def test_toggle_flag_removes_existing_flag(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.current_image = 0
    controller.parent.gps_map_controller.map_dialog = None
    controller.save_flagged_aoi_to_xml = MagicMock()
    controller.flagged_aois = {0: {0}}

    controller.toggle_aoi_flag_by_index(0)

    assert 0 not in controller.flagged_aois.get(0, set())


def test_toggle_flag_ignores_invalid_index(controller):
    controller.flagged_aois = {}
    controller.save_flagged_aoi_to_xml = MagicMock()
    controller.toggle_aoi_flag_by_index(-1)
    controller.toggle_aoi_flag_by_index(None)
    controller.save_flagged_aoi_to_xml.assert_not_called()


# ---------------------------------------------------------------------------
# find_aoi_by_number / go_to_aoi_number
# ---------------------------------------------------------------------------

def test_find_aoi_by_number_found(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(number=1), _aoi(number=2)]},
        {"areas_of_interest": [_aoi(number=3)]},
    ]
    assert controller.find_aoi_by_number(1) == (0, 0)
    assert controller.find_aoi_by_number(2) == (0, 1)
    assert controller.find_aoi_by_number(3) == (1, 0)


def test_find_aoi_by_number_missing(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(number=1)]}]
    assert controller.find_aoi_by_number(99) is None


def test_find_aoi_by_number_no_images(controller):
    controller.parent.images = []
    assert controller.find_aoi_by_number(1) is None


def test_go_to_aoi_number_not_found(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(number=1)]}]
    assert controller.go_to_aoi_number(999) is False


def test_go_to_aoi_number_single_image_selects(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(number=1)]},
        {"areas_of_interest": [_aoi(number=2, center=(40, 60))]},
    ]
    controller.parent.gallery_mode = False
    controller.parent.current_image = 0
    controller.aoi_index_to_visible_index = {0: 0}
    controller.select_aoi = MagicMock()

    result = controller.go_to_aoi_number(2)

    assert result is True
    # The parent image is loaded and the AOI selected.
    assert controller.parent.current_image == 1
    controller.parent._load_image.assert_called_once()
    controller.select_aoi.assert_called_once_with(0, 0)


def test_go_to_aoi_number_single_image_filtered_out(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(number=1)]}]
    controller.parent.gallery_mode = False
    controller.parent.current_image = 0
    controller.aoi_index_to_visible_index = {}  # AOI hidden by the active filter
    controller.select_aoi = MagicMock()

    assert controller.go_to_aoi_number(1) is False
    controller.select_aoi.assert_not_called()


def test_go_to_aoi_number_gallery_delegates(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(number=5)]}]
    controller.parent.gallery_mode = True
    controller.parent.gallery_controller.go_to_aoi.return_value = True

    assert controller.go_to_aoi_number(5) is True
    controller.parent.gallery_controller.go_to_aoi.assert_called_once_with(0, 0)


def test_go_to_aoi_number_gallery_filtered_out(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(number=5)]}]
    controller.parent.gallery_mode = True
    controller.parent.gallery_controller.go_to_aoi.return_value = False

    assert controller.go_to_aoi_number(5) is False


def test_go_to_aoi_number_single_image_rebuilds_stale_map(controller):
    """A freshly created AOI is found after the stale visible-index map rebuilds."""
    controller.parent.images = [{"areas_of_interest": [_aoi(number=1)]}]
    controller.parent.gallery_mode = False
    controller.parent.current_image = 0
    controller.aoi_index_to_visible_index = {}  # stale: missing the new AOI
    controller.select_aoi = MagicMock()

    def rebuild():
        controller.aoi_index_to_visible_index = {0: 0}
    controller.ui_component.refresh_aoi_display = MagicMock(side_effect=rebuild)

    assert controller.go_to_aoi_number(1) is True
    controller.ui_component.refresh_aoi_display.assert_called_once()
    controller.select_aoi.assert_called_once_with(0, 0)


# ---------------------------------------------------------------------------
# show_aoi_context_menu — Find Similar AOIs action
# ---------------------------------------------------------------------------

def _open_context_menu(controller, aoi_index, image_idx):
    """Open the AOI context menu with QMenu mocked; returns the added action mocks.

    Shiboken methods cannot be monkeypatched on the class, so the whole QMenu
    class is replaced in the controller module and the action mocks inspected.
    """
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPoint
    QApplication.instance() or QApplication([])

    actions = {}

    def make_action(text):
        action = MagicMock()
        actions[text] = action
        return action

    with patch("core.controllers.images.viewer.aoi.AOIController.QMenu") as menu_cls:
        menu_cls.return_value.addAction.side_effect = make_action
        controller.show_aoi_context_menu(
            QPoint(0, 0), MagicMock(), (10, 10), 100, None,
            aoi_index=aoi_index, image_idx=image_idx,
        )
    menu_cls.return_value.exec.assert_called_once()
    return actions


def test_context_menu_find_similar_triggers_controller(controller):
    actions = _open_context_menu(controller, aoi_index=0, image_idx=1)

    assert "Find Similar AOIs" in actions
    action = actions["Find Similar AOIs"]
    action.setEnabled.assert_called_once_with(True)

    triggered_handler = action.triggered.connect.call_args[0][0]
    triggered_handler()
    controller.parent.similarity_controller.find_similar_for_selected.assert_called_once_with(
        image_idx=1, aoi_idx=0)


def test_context_menu_find_similar_disabled_without_index(controller):
    actions = _open_context_menu(controller, aoi_index=None, image_idx=None)

    actions["Find Similar AOIs"].setEnabled.assert_called_once_with(False)


# ---------------------------------------------------------------------------
# Bulk flag / comment setters
# ---------------------------------------------------------------------------

def _bulk_parent():
    """Parent mock with two images, real AOI dicts, and XML elements attached."""
    import xml.etree.ElementTree as ET
    parent = _mock_parent(images=[
        {"areas_of_interest": [
            _aoi(center=(10, 10), xml=ET.Element("area_of_interest")),
            _aoi(center=(20, 20), xml=ET.Element("area_of_interest")),
        ]},
        {"areas_of_interest": [
            _aoi(center=(30, 30), xml=ET.Element("area_of_interest")),
        ]},
    ])
    parent.xml_path = "results.xml"
    parent.xml_service = MagicMock()
    parent.gallery_controller = MagicMock()
    return parent


@pytest.fixture
def bulk_controller():
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        return AOIController(_bulk_parent())


def test_flag_change_is_written_through_the_shared_save_path(bulk_controller):
    """Flags used to call the XML service inside `except Exception: pass`,
    so a failed write left a flag on screen that was never on disk."""
    bulk_controller.parent.images[0]["path"] = "a.jpg"
    bulk_controller.parent.images[0]["areas_of_interest"][1]["number"] = 7

    bulk_controller.save_flagged_aoi_to_xml(0, 1, True)

    aoi = bulk_controller.parent.images[0]["areas_of_interest"][1]
    assert aoi["flagged"] is True
    assert aoi["xml"].get("flagged") == "True"
    bulk_controller.parent.save_results.assert_called_once()
    operation = bulk_controller.parent.save_results.call_args[0][0]
    assert "AOI 7" in operation and "a.jpg" in operation
    bulk_controller.parent.xml_service.save_xml_file.assert_not_called()


def test_comment_change_is_written_through_the_shared_save_path(bulk_controller):
    bulk_controller.save_aoi_comment_to_xml(1, 0, "red jacket")

    aoi = bulk_controller.parent.images[1]["areas_of_interest"][0]
    assert aoi["user_comment"] == "red jacket"
    assert aoi["xml"].get("user_comment") == "red jacket"
    bulk_controller.parent.save_results.assert_called_once()
    bulk_controller.parent.xml_service.save_xml_file.assert_not_called()


def test_a_flag_whose_write_failed_stays_set_in_the_viewer(bulk_controller):
    """Nothing is rolled back: the next successful save carries it."""
    bulk_controller.parent.save_results.return_value = False

    bulk_controller.toggle_aoi_flag_by_index(1)

    assert bulk_controller.flagged_aois == {0: {1}}
    assert bulk_controller.parent.images[0]["areas_of_interest"][1]["flagged"] is True


def test_set_aoi_flags_bulk_flags_and_saves_once(bulk_controller):
    applied = bulk_controller.set_aoi_flags_bulk([(0, 0), (0, 1), (1, 0), (9, 9)], True)

    assert applied == 3
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["flagged"] is True
    assert images[0]["areas_of_interest"][1]["flagged"] is True
    assert images[1]["areas_of_interest"][0]["flagged"] is True
    assert images[0]["areas_of_interest"][0]["xml"].get("flagged") == "True"
    assert bulk_controller.flagged_aois == {0: {0, 1}, 1: {0}}
    bulk_controller.parent.save_results.assert_called_once()
    bulk_controller.parent.gallery_controller.refresh_gallery.assert_called_once()
    # Current image (0) was touched -> single-image display refreshed
    bulk_controller.ui_component.refresh_aoi_display.assert_called_once()


def test_set_aoi_flags_bulk_unflag(bulk_controller):
    bulk_controller.set_aoi_flags_bulk([(0, 0), (1, 0)], True)
    bulk_controller.parent.save_results.reset_mock()

    applied = bulk_controller.set_aoi_flags_bulk([(0, 0), (1, 0)], False)

    assert applied == 2
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["flagged"] is False
    assert images[0]["areas_of_interest"][0]["xml"].get("flagged") == "False"
    assert bulk_controller.flagged_aois == {0: set(), 1: set()}
    bulk_controller.parent.save_results.assert_called_once()


def test_set_aoi_flags_bulk_empty_and_invalid(bulk_controller):
    assert bulk_controller.set_aoi_flags_bulk([], True) == 0
    assert bulk_controller.set_aoi_flags_bulk([(9, 9), (None, 0)], True) == 0
    bulk_controller.parent.save_results.assert_not_called()


def test_set_aoi_comments_bulk_sets_text(bulk_controller):
    applied = bulk_controller.set_aoi_comments_bulk([(0, 0), (1, 0)], "orange tarp")

    assert applied == 2
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["user_comment"] == "orange tarp"
    assert images[1]["areas_of_interest"][0]["user_comment"] == "orange tarp"
    assert images[0]["areas_of_interest"][0]["xml"].get("user_comment") == "orange tarp"
    bulk_controller.parent.save_results.assert_called_once()


def test_set_aoi_comments_bulk_empty_clears_attribute(bulk_controller):
    bulk_controller.set_aoi_comments_bulk([(0, 0)], "note")
    assert bulk_controller.parent.images[0]["areas_of_interest"][0]["xml"].get("user_comment") == "note"

    bulk_controller.set_aoi_comments_bulk([(0, 0)], "")

    aoi = bulk_controller.parent.images[0]["areas_of_interest"][0]
    assert aoi["user_comment"] == ""
    assert "user_comment" not in aoi["xml"].attrib


# ---------------------------------------------------------------------------
# delete_aoi keeps flagged_aois aligned with the AOI list
# ---------------------------------------------------------------------------

def _confirm_delete():
    from PySide6.QtWidgets import QMessageBox
    return patch.object(QMessageBox, "question", return_value=QMessageBox.Yes)


def _hand_drawn(controller, image_idx, aoi_idx):
    """Mark an AOI as drawn by the reviewer - the only kind that can be deleted."""
    controller.parent.images[image_idx]["areas_of_interest"][aoi_idx]["user_created"] = True


def test_delete_unflagged_aoi_shifts_later_flag_down(bulk_controller):
    """Deleting an unflagged AOI before a flagged one must re-index the flag;
    otherwise the survivor reads as unflagged and drops out of KML/CalTopo/PDF
    exports until the results are reopened."""
    _hand_drawn(bulk_controller, 0, 0)
    bulk_controller.set_aoi_flags_bulk([(0, 1)], True)
    survivor = bulk_controller.parent.images[0]["areas_of_interest"][1]

    with _confirm_delete():
        bulk_controller.delete_aoi(0)

    assert bulk_controller.parent.images[0]["areas_of_interest"] == [survivor]
    assert bulk_controller.flagged_aois == {0: {0}}


def test_delete_flagged_aoi_removes_its_flag(bulk_controller):
    _hand_drawn(bulk_controller, 0, 0)
    bulk_controller.set_aoi_flags_bulk([(0, 0)], True)

    with _confirm_delete():
        bulk_controller.delete_aoi(0)

    assert len(bulk_controller.parent.images[0]["areas_of_interest"]) == 1
    assert bulk_controller.flagged_aois == {0: set()}


# ---------------------------------------------------------------------------
# delete_aoi: only AOIs the reviewer drew
# ---------------------------------------------------------------------------

_AOI_MODULE = "core.controllers.images.viewer.aoi.AOIController"


def test_a_detection_without_stored_pixels_cannot_be_deleted(bulk_controller):
    """'detected_pixels' is only persisted for detections of up to 100
    pixels, so after a reload every larger one lacked it - and was taken for
    hand-drawn: a trash icon and one confirmation removed it for good."""
    aoi = bulk_controller.parent.images[0]["areas_of_interest"][0]
    aoi["user_created"] = False
    assert "detected_pixels" not in aoi

    with patch(f"{_AOI_MODULE}.QMessageBox") as box:
        bulk_controller.delete_aoi(0)

    box.warning.assert_called_once()
    box.question.assert_not_called()
    assert bulk_controller.parent.images[0]["areas_of_interest"][0] is aoi
    bulk_controller.parent.save_results.assert_not_called()


def test_a_detection_with_stored_pixels_cannot_be_deleted(bulk_controller):
    aoi = bulk_controller.parent.images[0]["areas_of_interest"][0]
    aoi["detected_pixels"] = [(10, 10), (11, 10)]

    with patch(f"{_AOI_MODULE}.QMessageBox") as box:
        bulk_controller.delete_aoi(0)

    box.warning.assert_called_once()
    assert len(bulk_controller.parent.images[0]["areas_of_interest"]) == 2


def test_a_hand_drawn_aoi_can_be_deleted_after_confirming(bulk_controller):
    _hand_drawn(bulk_controller, 0, 1)

    with patch(f"{_AOI_MODULE}.QMessageBox") as box:
        box.Yes, box.No = 1, 0
        box.question.return_value = box.Yes
        bulk_controller.delete_aoi(1)

    box.warning.assert_not_called()
    assert len(bulk_controller.parent.images[0]["areas_of_interest"]) == 1
    bulk_controller.parent.save_results.assert_called_once()


def test_an_aoi_drawn_in_this_session_can_be_deleted(bulk_controller):
    """create_aoi_from_circle marks what it makes."""
    import numpy as np
    parent = bulk_controller.parent
    parent.current_image_array = np.zeros((100, 100, 3), dtype=np.uint8)
    bulk_controller.create_aoi_from_circle(50, 50, 10)
    assert parent.images[0]["areas_of_interest"][-1]["user_created"] is True

    with patch(f"{_AOI_MODULE}.QMessageBox") as box:
        box.Yes, box.No = 1, 0
        box.question.return_value = box.Yes
        bulk_controller.delete_aoi(2)

    assert len(parent.images[0]["areas_of_interest"]) == 2


# ---------------------------------------------------------------------------
# area_of_interest_click (thumbnail click must SELECT, not just zoom)
# ---------------------------------------------------------------------------

def _thumb(name, center=(120, 80)):
    img = MagicMock()
    img.objectName.return_value = name
    img.center = center
    return img


def test_thumbnail_click_selects_and_zooms(controller):
    """Clicking the AOI thumbnail must run the full selection path (list
    styling, overlays, GPS-map marker), not only zoom the main image -
    field report: the map marker never appeared for thumbnail clicks."""
    controller.aoi_index_to_visible_index = {2: 1}
    controller.select_aoi = MagicMock()

    controller.area_of_interest_click(10, 10, _thumb("highlight2"))

    controller.select_aoi.assert_called_once_with(2, 1)
    controller.parent.main_image.zoomToArea.assert_called_once_with((120, 80), 6)


def test_thumbnail_click_with_unmapped_index_still_selects(controller):
    controller.aoi_index_to_visible_index = {}
    controller.select_aoi = MagicMock()

    controller.area_of_interest_click(0, 0, _thumb("highlight0"))

    controller.select_aoi.assert_called_once_with(0, -1)


def test_thumbnail_click_with_odd_name_only_zooms(controller):
    controller.select_aoi = MagicMock()

    controller.area_of_interest_click(0, 0, _thumb("somethingelse"))

    controller.select_aoi.assert_not_called()
    controller.parent.main_image.zoomToArea.assert_called_once()


# ---------------------------------------------------------------------------
# Review-activity log hook: select_aoi is the single convergence point
# ---------------------------------------------------------------------------

def test_select_aoi_records_selection_with_number_and_mode(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.images[0]["areas_of_interest"][0]["number"] = 42
    controller.parent.current_image = 0
    controller.parent.gallery_mode = False
    log = MagicMock()
    controller.parent.interaction_log = log

    controller.select_aoi(0, 0)

    log.record_selection.assert_called_once_with(42, 'single')


def test_select_aoi_records_gallery_mode(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.images[0]["areas_of_interest"][0]["number"] = 7
    controller.parent.current_image = 0
    controller.parent.gallery_mode = True
    log = MagicMock()
    controller.parent.interaction_log = log

    controller.select_aoi(0, 0)

    assert log.record_selection.call_args.args == (7, 'gallery')


def test_deselect_ends_the_open_interval(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    log = MagicMock()
    controller.parent.interaction_log = log

    controller.select_aoi(-1, -1)

    log.record_selection.assert_not_called()
    log.end_current_interval.assert_called_once()


# ---------------------------------------------------------------------------
# The selection belongs to one image: clear_selection drops it
# ---------------------------------------------------------------------------

def test_clear_selection_deselects_through_the_single_selection_path(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(), _aoi()]}]
    controller.parent.current_image = 0
    controller.parent.gallery_mode = False
    controller.select_aoi(1, 1)
    log = MagicMock()
    controller.parent.interaction_log = log
    controller.parent.aoi_overlay_controller.reset_mock()

    controller.clear_selection()

    assert controller.selected_aoi_index == -1
    assert controller.get_selected_aoi() is None
    log.end_current_interval.assert_called_once()
    controller.parent.aoi_overlay_controller.clear.assert_called_once()


def test_clear_selection_without_a_selection_does_nothing(controller):
    log = MagicMock()
    controller.parent.interaction_log = log

    controller.clear_selection()

    log.end_current_interval.assert_not_called()
    controller.parent.gps_map_controller.update_aoi_on_map.assert_not_called()


def test_flag_key_does_nothing_once_the_selection_is_cleared(bulk_controller):
    """F after an image change used to flag the AOI that happened to sit at
    the previous image's selected index."""
    bulk_controller.select_aoi(1, 1)
    bulk_controller.clear_selection()

    bulk_controller.toggle_aoi_flag()

    assert bulk_controller.flagged_aois == {}
    bulk_controller.parent.save_results.assert_not_called()


def test_a_deselect_does_not_search_the_gallery_for_a_tile(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.current_image = 0
    controller.parent.gallery_mode = True
    controller.select_aoi(0, 0)
    controller.parent.gallery_controller.reset_mock()

    controller.clear_selection()

    controller.parent.gallery_controller.sync_selection_from_aoi_controller.assert_not_called()


# ---------------------------------------------------------------------------
# Duplicate marking (an AOI is flagged, a duplicate, or neither)
# ---------------------------------------------------------------------------

def _duplicate_parent():
    """Two images of numbered AOIs with XML elements; #1 is flagged."""
    import xml.etree.ElementTree as ET
    parent = _mock_parent(images=[
        {"areas_of_interest": [
            _aoi(center=(10, 10), number=1, flagged=True, xml=ET.Element("areas_of_interest")),
            _aoi(center=(20, 20), number=2, xml=ET.Element("areas_of_interest")),
        ]},
        {"areas_of_interest": [
            _aoi(center=(30, 30), number=3, flagged=True, xml=ET.Element("areas_of_interest")),
        ]},
    ])
    parent.xml_path = "results.xml"
    parent.xml_service = MagicMock()
    parent.gallery_controller = MagicMock()
    parent.gps_map_controller = None
    return parent


@pytest.fixture
def dup_controller():
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        controller = AOIController(_duplicate_parent())
        controller.initialize_from_xml(controller.parent.images)
        return controller


def test_set_aoi_duplicates_bulk_links_unflags_and_saves_once(dup_controller):
    change = dup_controller.set_aoi_duplicates_bulk([(0, 1), (1, 0)], (0, 0))

    assert change.primary == (0, 0)
    assert change.count == 2
    images = dup_controller.parent.images
    duplicate = images[1]["areas_of_interest"][0]
    assert duplicate["duplicate_of"] == 1
    assert duplicate["flagged"] is False
    assert duplicate["xml"].get("duplicate_of") == "1"
    assert duplicate["xml"].get("flagged") == "False"
    assert images[0]["areas_of_interest"][1]["xml"].get("duplicate_of") == "1"
    # #3 left the flagged set (exports iterate it), #1 stays
    assert dup_controller.flagged_aois == {0: {0}, 1: set()}
    dup_controller.parent.save_results.assert_called_once()
    dup_controller.parent.gallery_controller.refresh_review_state.assert_called_once()
    dup_controller.ui_component.refresh_aoi_display.assert_called_once()


def test_set_aoi_duplicates_bulk_nothing_changed_does_not_save(dup_controller):
    change = dup_controller.set_aoi_duplicates_bulk([(0, 0), (9, 9)], (0, 0))

    assert change.count == 0
    dup_controller.parent.save_results.assert_not_called()


def test_clear_aoi_duplicates_bulk_removes_the_attribute(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (0, 0))
    dup_controller.parent.save_results.reset_mock()

    change = dup_controller.clear_aoi_duplicates_bulk([(0, 1)])

    aoi = dup_controller.parent.images[0]["areas_of_interest"][1]
    assert change.count == 1
    assert "duplicate_of" not in aoi
    assert "duplicate_of" not in aoi["xml"].attrib
    dup_controller.parent.save_results.assert_called_once()


def test_unmark_duplicate_only_acts_on_duplicates(dup_controller):
    assert dup_controller.unmark_duplicate(0, 1) is False
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (0, 0))

    assert dup_controller.unmark_duplicate(0, 1) is True

    assert "duplicate_of" not in dup_controller.parent.images[0]["areas_of_interest"][1]
    toast = dup_controller.parent.status_controller.show_toast.call_args[0][0]
    assert "#2" in toast and "#1" in toast


def test_flag_toggle_on_a_duplicate_removes_the_mark_without_flagging(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (0, 0))
    dup_controller.parent.current_image = 0

    dup_controller.toggle_aoi_flag_by_index(1)

    aoi = dup_controller.parent.images[0]["areas_of_interest"][1]
    assert "duplicate_of" not in aoi
    assert aoi.get("flagged", False) is False
    assert 1 not in dup_controller.flagged_aois[0]


def test_flagging_drops_a_stale_duplicate_link(dup_controller):
    aoi = dup_controller.parent.images[0]["areas_of_interest"][1]
    aoi["duplicate_of"] = 99          # primary no longer exists
    aoi["xml"].set("duplicate_of", "99")

    dup_controller.save_flagged_aoi_to_xml(0, 1, True)

    assert aoi["flagged"] is True
    assert "duplicate_of" not in aoi
    assert "duplicate_of" not in aoi["xml"].attrib


def test_bulk_flag_replaces_a_duplicate_mark(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(1, 0)], (0, 0))

    dup_controller.set_aoi_flags_bulk([(1, 0)], True)

    aoi = dup_controller.parent.images[1]["areas_of_interest"][0]
    assert aoi["flagged"] is True
    assert "duplicate_of" not in aoi
    assert "duplicate_of" not in aoi["xml"].attrib


def test_flagged_only_filter_keeps_duplicates(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (1, 0))
    dup_controller.filter_flagged_only = True
    aois = list(enumerate(dup_controller.parent.images[0]["areas_of_interest"]))

    filtered = dup_controller.filter_aois_with_indices(aois, 0)

    assert [index for index, _ in filtered] == [0, 1]


def test_flagged_only_filter_drops_orphaned_duplicate_links(dup_controller):
    dup_controller.parent.images[0]["areas_of_interest"][1]["duplicate_of"] = 99
    dup_controller.filter_flagged_only = True
    aois = list(enumerate(dup_controller.parent.images[0]["areas_of_interest"]))

    assert [index for index, _ in dup_controller.filter_aois_with_indices(aois, 0)] == [0]


def test_hide_duplicates_filter_shows_only_originals(dup_controller):
    # #2 and #3 are repeats of #1: both go, #1 stays
    dup_controller.set_aoi_duplicates_bulk([(0, 1), (1, 0)], (0, 0))
    dup_controller.filter_hide_duplicates = True
    images = dup_controller.parent.images

    first = dup_controller.filter_aois_with_indices(list(enumerate(images[0]["areas_of_interest"])), 0)
    second = dup_controller.filter_aois_with_indices(list(enumerate(images[1]["areas_of_interest"])), 1)

    assert [index for index, _ in first] == [0]
    assert second == []


def test_hide_duplicates_filter_keeps_unflagged_aois_and_orphaned_links(dup_controller):
    # #2 points at a deleted primary, so it is not a duplicate and stays visible
    dup_controller.parent.images[0]["areas_of_interest"][1]["duplicate_of"] = 99
    dup_controller.filter_hide_duplicates = True
    aois = list(enumerate(dup_controller.parent.images[0]["areas_of_interest"]))

    assert [index for index, _ in dup_controller.filter_aois_with_indices(aois, 0)] == [0, 1]


def test_hide_duplicates_with_flagged_only_leaves_the_reported_aois(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (0, 0))
    dup_controller.filter_flagged_only = True
    dup_controller.filter_hide_duplicates = True
    images = dup_controller.parent.images

    first = dup_controller.filter_aois_with_indices(list(enumerate(images[0]["areas_of_interest"])), 0)
    second = dup_controller.filter_aois_with_indices(list(enumerate(images[1]["areas_of_interest"])), 1)

    assert [index for index, _ in first] == [0]
    assert [index for index, _ in second] == [0]


def test_set_filters_reads_hide_duplicates_and_defaults_off(dup_controller):
    dup_controller.set_filters({"hide_duplicates": True})
    assert dup_controller.filter_hide_duplicates is True
    dup_controller.parent.gallery_controller.set_filters.assert_called_with({"hide_duplicates": True})

    # Filter dicts saved before the option existed have no key
    dup_controller.set_filters({"flagged_only": True})
    assert dup_controller.filter_hide_duplicates is False


def test_context_menu_mark_as_duplicate_triggers_controller(dup_controller):
    actions = _open_context_menu(dup_controller, aoi_index=1, image_idx=0)

    action = actions["Mark as Duplicate..."]
    action.setEnabled.assert_called_once_with(True)
    action.triggered.connect.call_args[0][0]()
    dup_controller.parent.similarity_controller.mark_duplicate_for_selected.assert_called_once_with(
        image_idx=0, aoi_idx=1)


def test_context_menu_offers_unmark_on_a_duplicate(dup_controller):
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (0, 0))

    actions = _open_context_menu(dup_controller, aoi_index=1, image_idx=None)

    assert "Mark as Duplicate..." not in actions
    actions["Not a Duplicate of AOI #1"].triggered.connect.call_args[0][0]()
    assert "duplicate_of" not in dup_controller.parent.images[0]["areas_of_interest"][1]


def test_context_menu_mark_as_duplicate_disabled_without_aoi(controller):
    actions = _open_context_menu(controller, aoi_index=None, image_idx=None)

    actions["Mark as Duplicate..."].setEnabled.assert_called_once_with(False)


def test_deleting_a_primary_releases_its_duplicates(dup_controller):
    import xml.etree.ElementTree as ET
    from PySide6.QtWidgets import QMessageBox
    parent = dup_controller.parent
    image_xml = ET.Element("image")
    custom = _aoi(center=(40, 40), number=4, user_created=True, xml=ET.SubElement(image_xml, "areas_of_interest"))
    parent.images[1]["areas_of_interest"].append(custom)
    parent.images[1]["xml"] = image_xml
    dup_controller.set_aoi_duplicates_bulk([(0, 1)], (1, 1))
    parent.current_image = 1

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox.question",
               return_value=QMessageBox.Yes):
        dup_controller.delete_aoi(1)

    released = parent.images[0]["areas_of_interest"][1]
    assert "duplicate_of" not in released
    assert "duplicate_of" not in released["xml"].attrib
    assert len(parent.images[1]["areas_of_interest"]) == 1


# ---------------------------------------------------------------------------
# Selection safety: F must never act on an AOI the operator cannot see
# ---------------------------------------------------------------------------

def _selectable(controller, images=None):
    controller.parent.images = images or [{"areas_of_interest": [_aoi(), _aoi()]},
                                          {"areas_of_interest": [_aoi(), _aoi()]}]
    controller.parent.current_image = 0
    controller.parent.interaction_log = None
    controller.toggle_aoi_flag_by_index = MagicMock()
    return controller


def test_f_flags_a_visible_selection(controller):
    _selectable(controller)
    controller.aoi_index_to_visible_index = {0: 0, 1: 1}
    controller.select_aoi(1, 1)

    controller.toggle_aoi_flag()

    controller.toggle_aoi_flag_by_index.assert_called_once_with(1)


def test_f_ignores_a_selection_hidden_by_a_filter(controller):
    _selectable(controller)
    controller.aoi_index_to_visible_index = {0: 0, 1: 1}
    controller.select_aoi(1, 1)
    controller.aoi_index_to_visible_index = {0: 0}  # a filter now hides AOI 1

    controller.toggle_aoi_flag()

    controller.toggle_aoi_flag_by_index.assert_not_called()


def test_f_ignores_a_selection_made_on_another_image(controller):
    _selectable(controller)
    controller.aoi_index_to_visible_index = {0: 0, 1: 1}
    controller.select_aoi(1, 1)
    controller.parent.current_image = 1  # same index names a different AOI here

    assert not controller.has_actionable_selection()
    controller.toggle_aoi_flag()

    controller.toggle_aoi_flag_by_index.assert_not_called()


def test_loading_another_image_clears_the_selection(controller):
    _selectable(controller)
    controller.select_aoi(1, 1)
    controller.parent.current_image = 1

    controller.load_areas_of_interest(None, [])

    assert controller.selected_aoi_index == -1


def test_reloading_the_same_image_keeps_the_selection(controller):
    _selectable(controller)
    controller.select_aoi(1, 1)

    controller.load_areas_of_interest(None, [])

    assert controller.selected_aoi_index == 1


# ---------------------------------------------------------------------------
# Filters through the controller (decision shared with the gallery)
# ---------------------------------------------------------------------------

def test_filter_comment_wildcard_spans_characters(controller):
    aois = [_aoi(user_comment="red sports car"), _aoi(user_comment="car, red")]
    controller.filter_comment_pattern = "red*car"
    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)
    assert [i for i, _ in result] == [0]


def test_filter_flagged_only_hides_duplicates_of_unflagged_aois(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(number=1), _aoi(number=2)]},
        {"areas_of_interest": [_aoi(number=3, duplicate_of=1), _aoi(number=4, duplicate_of=2)]},
    ]
    controller.flagged_aois = {0: {0}}
    controller.filter_flagged_only = True
    aois = controller.parent.images[1]["areas_of_interest"]

    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=1)

    assert [i for i, _ in result] == [0]


def test_filter_temperature_bound_matches_the_displayed_value(controller):
    controller.parent.is_thermal = True
    controller.parent.temperature_unit = "F"
    aois = [_aoi(temperature=37.7778)]  # shown as 100.0 °F
    controller.filter_temperature_max = (100.0 - 32.0) / 1.8

    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)

    assert len(result) == 1


def test_colour_filter_does_not_apply_to_thermal_imagery(controller):
    controller.parent.is_thermal = True
    aois = [_aoi(color_info={"hue_degrees": 200, "rgb": (0, 0, 255), "hex": "#0000ff"})]
    controller.filter_color_hue = 0
    controller.filter_color_range = 10

    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)

    assert len(result) == 1


def test_an_achromatic_aoi_does_not_match_a_red_filter(controller):
    aois = [_aoi(color_info={"hue_degrees": 0, "rgb": (255, 0, 0), "hex": "#ff0000", "avg_rgb": (230, 230, 228)}),
            _aoi(color_info={"hue_degrees": 0, "rgb": (255, 0, 0), "hex": "#ff0000", "avg_rgb": (220, 30, 30)})]
    controller.filter_color_hue = 0
    controller.filter_color_range = 20

    result = controller.filter_aois_with_indices(list(enumerate(aois)), img_idx=0)

    assert [i for i, _ in result] == [1]


# ---------------------------------------------------------------------------
# Active-filter indicator and problem reporting
# ---------------------------------------------------------------------------

def test_filter_status_text_is_empty_without_filters(controller):
    assert controller.filter_status_text() == ""


def test_filter_status_text_names_the_active_filters(controller):
    controller.filter_flagged_only = True
    controller.filter_area_max = 100
    text = controller.filter_status_text()
    assert "flagged only" in text
    assert "pixel area" in text


def test_filter_indicator_marks_the_button(controller):
    controller.refresh_aoi_display = MagicMock()
    controller.set_filters({"area_min": 10})

    style = controller.parent.ui_style_controller
    style.update_toolbutton_style.assert_called_with(controller.parent.filterButton, True, 'filter_active')
    tooltip = controller.parent.filterButton.setToolTip.call_args[0][0]
    assert "pixel area" in tooltip


def test_filter_indicator_clears_when_filters_are_cleared(controller):
    controller.refresh_aoi_display = MagicMock()
    controller.set_filters({"area_min": 10})
    controller.set_filters({})

    controller.parent.ui_style_controller.update_toolbutton_style.assert_called_with(
        controller.parent.filterButton, False, 'filter_active')


def test_an_unreadable_mask_is_reported_to_the_operator(controller, tmp_path):
    controller.refresh_aoi_display = MagicMock()
    controller.set_filters({"mask_filter_path": str(tmp_path / "missing.png")})

    controller.parent.status_controller.show_toast.assert_called_once()
    assert "mask" in controller.filter_status_text().lower()


def test_a_readable_mask_is_not_reported(controller, tmp_path):
    import cv2
    path = tmp_path / "mask.png"
    cv2.imwrite(str(path), np.full((4, 4), 255, dtype=np.uint8))
    controller.refresh_aoi_display = MagicMock()

    controller.set_filters({"mask_filter_path": str(path)})

    controller.parent.status_controller.show_toast.assert_not_called()


# ---------------------------------------------------------------------------
# Temperatures for AOIs analysis did not measure
# ---------------------------------------------------------------------------

def test_thermal_load_backfills_missing_temperatures_and_tells_the_gallery(controller):
    measured = _aoi(center=(5, 5), radius=2, temperature=12.0)
    drawn = _aoi(center=(5, 5), radius=2)
    controller.parent.images = [{"path": "a.jpg", "areas_of_interest": [measured, drawn]}]
    controller.parent.current_image = 0

    controller.on_thermal_data_loaded(0, np.full((10, 10), 30.0), "C")

    assert measured["temperature"] == 12.0
    assert drawn["temperature"] == pytest.approx(30.0)
    controller.parent.gallery_controller.notify_aois_changed.assert_called_once_with(0)


def test_thermal_load_with_nothing_to_fill_does_not_refresh(controller):
    controller.parent.images = [{"path": "a.jpg", "areas_of_interest": [_aoi(temperature=1.0)]}]

    controller.on_thermal_data_loaded(0, np.full((10, 10), 30.0), "C")

    controller.parent.gallery_controller.notify_aois_changed.assert_not_called()


def test_current_temperature_data_comes_from_the_thermal_controller(controller):
    controller.parent.images = [{"path": "a.jpg"}]
    controller.parent.current_image = 0
    data = np.zeros((2, 2))
    controller.parent.thermal_controller.temperature_data_for.return_value = data

    assert controller.current_temperature_data() is data
    controller.parent.thermal_controller.temperature_data_for.assert_called_once_with("a.jpg")
