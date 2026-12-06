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


def test_sort_by_confidence_puts_missing_last_asc(controller):
    # An AOI with no confidence is not "the least confident": it goes after
    # every scored AOI, the same way missing temperatures do.
    aois = [_aoi(), _aoi(confidence=0.5), _aoi(confidence=0.1)]
    controller.sort_method = "confidence_asc"
    result = controller.sort_aois_with_indices(aois)
    assert [a.get("confidence") for _, a in result] == [0.1, 0.5, None]


def test_sort_by_confidence_puts_missing_last_desc(controller):
    aois = [_aoi(), _aoi(confidence=0.5), _aoi(confidence=0.9)]
    controller.sort_method = "confidence_desc"
    result = controller.sort_aois_with_indices(aois)
    assert [a.get("confidence") for _, a in result] == [0.9, 0.5, None]


def test_sort_by_confidence_tolerates_explicit_none(controller):
    # A stored None used to raise inside sort() and leave the list unsorted.
    aois = [_aoi(confidence=0.5), {"center": (1, 1), "radius": 5, "area": 10, "confidence": None},
            _aoi(confidence=0.1)]
    controller.sort_method = "confidence_asc"
    result = controller.sort_aois_with_indices(aois)
    assert [a.get("confidence") for _, a in result] == [0.1, 0.5, None]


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
# _invalidate_mask_cache
# ---------------------------------------------------------------------------

def test_invalidate_mask_cache_clears_all(controller):
    controller._mask_image_raw = "fake"
    controller._mask_cache = {(100, 100): np.zeros((100, 100))}
    controller._mask_cache_path = "/path"
    controller._invalidate_mask_cache()
    assert controller._mask_image_raw is None
    assert controller._mask_cache == {}
    assert controller._mask_cache_path is None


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


def test_set_aoi_flags_bulk_flags_and_saves_once(bulk_controller):
    applied = bulk_controller.set_aoi_flags_bulk([(0, 0), (0, 1), (1, 0), (9, 9)], True)

    assert applied == 3
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["flagged"] is True
    assert images[0]["areas_of_interest"][1]["flagged"] is True
    assert images[1]["areas_of_interest"][0]["flagged"] is True
    assert images[0]["areas_of_interest"][0]["xml"].get("flagged") == "True"
    assert bulk_controller.flagged_aois == {0: {0, 1}, 1: {0}}
    bulk_controller.parent.xml_service.save_xml_file.assert_called_once_with("results.xml")
    bulk_controller.parent.gallery_controller.refresh_gallery.assert_called_once()
    # Current image (0) was touched -> single-image display refreshed
    bulk_controller.ui_component.refresh_aoi_display.assert_called_once()


def test_set_aoi_flags_bulk_unflag(bulk_controller):
    bulk_controller.set_aoi_flags_bulk([(0, 0), (1, 0)], True)
    bulk_controller.parent.xml_service.reset_mock()

    applied = bulk_controller.set_aoi_flags_bulk([(0, 0), (1, 0)], False)

    assert applied == 2
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["flagged"] is False
    assert images[0]["areas_of_interest"][0]["xml"].get("flagged") == "False"
    assert bulk_controller.flagged_aois == {0: set(), 1: set()}
    bulk_controller.parent.xml_service.save_xml_file.assert_called_once()


def test_set_aoi_flags_bulk_empty_and_invalid(bulk_controller):
    assert bulk_controller.set_aoi_flags_bulk([], True) == 0
    assert bulk_controller.set_aoi_flags_bulk([(9, 9), (None, 0)], True) == 0
    bulk_controller.parent.xml_service.save_xml_file.assert_not_called()


def test_set_aoi_comments_bulk_sets_text(bulk_controller):
    applied = bulk_controller.set_aoi_comments_bulk([(0, 0), (1, 0)], "orange tarp")

    assert applied == 2
    images = bulk_controller.parent.images
    assert images[0]["areas_of_interest"][0]["user_comment"] == "orange tarp"
    assert images[1]["areas_of_interest"][0]["user_comment"] == "orange tarp"
    assert images[0]["areas_of_interest"][0]["xml"].get("user_comment") == "orange tarp"
    bulk_controller.parent.xml_service.save_xml_file.assert_called_once_with("results.xml")


def test_set_aoi_comments_bulk_empty_clears_attribute(bulk_controller):
    bulk_controller.set_aoi_comments_bulk([(0, 0)], "note")
    assert bulk_controller.parent.images[0]["areas_of_interest"][0]["xml"].get("user_comment") == "note"

    bulk_controller.set_aoi_comments_bulk([(0, 0)], "")

    aoi = bulk_controller.parent.images[0]["areas_of_interest"][0]
    assert aoi["user_comment"] == ""
    assert "user_comment" not in aoi["xml"].attrib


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
# User-created detection (what the delete action is allowed to remove)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("aoi, expected", [
    # Current files mark drawn AOIs explicitly.
    ({"center": (1, 1), "user_created": True}, True),
    ({"center": (1, 1), "user_created": True, "contour": [[0, 0]]}, True),
    # A detection whose >100 pixel list was not persisted still has its contour.
    ({"center": (1, 1), "area": 900.0, "contour": [[0, 0], [5, 0], [5, 5]]}, False),
    ({"center": (1, 1), "detected_pixels": [(1, 1)]}, False),
    ({"center": (1, 1), "confidence": 0.7}, False),
    ({"center": (1, 1), "raw_score": 3.2, "score_type": "anomaly"}, False),
    # Drawn before the user_created attribute existed: no algorithm field at all.
    ({"center": (1, 1), "radius": 20, "area": 1256.0}, True),
    # Cache backfill can add colour/temperature to any AOI, drawn ones included.
    ({"center": (1, 1), "color_info": {"hue_degrees": 10}, "temperature": 21.5}, True),
    ({}, False),
    (None, False),
])
def test_is_user_created(controller, aoi, expected):
    assert controller.is_user_created(aoi) is expected


# ---------------------------------------------------------------------------
# flagged_aois is a position index: it must follow the AOIs when they move
# ---------------------------------------------------------------------------

def test_rebuild_flag_index_reads_the_aoi_dicts(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(), _aoi(flagged=True)]},
        {"areas_of_interest": [_aoi(flagged=True)]},
    ]
    controller.flagged_aois = {0: {0}, 5: {9}}  # stale

    controller.rebuild_flag_index()

    assert controller.flagged_aois == {0: {1}, 1: {0}}


def _deletable_controller(controller, aois):
    controller.parent.images = [{"areas_of_interest": aois}]
    controller.parent.current_image = 0
    controller.rebuild_flag_index()
    return controller


def test_delete_unflagged_aoi_moves_flags_of_later_aois(controller):
    drawn = _aoi(user_created=True)
    kept = _aoi(contour=[[0, 0]])
    flagged = _aoi(contour=[[0, 0]], flagged=True)
    _deletable_controller(controller, [drawn, kept, flagged])
    assert controller.flagged_aois == {0: {2}}

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox") as box:
        box.Yes, box.No = 1, 2
        box.question.return_value = box.Yes
        controller.delete_aoi(0)

    # The flagged AOI is now at position 1; the flag went with it.
    assert controller.parent.images[0]["areas_of_interest"] == [kept, flagged]
    assert controller.flagged_aois == {0: {1}}


def test_delete_refuses_detection_whose_pixel_list_was_not_persisted(controller):
    # Reloaded detections over 100 px have no detected_pixels; they still
    # must not be treated as user-drawn.
    detection = {"center": (10, 10), "radius": 30, "area": 900.0, "contour": [[0, 0], [9, 9]]}
    _deletable_controller(controller, [detection])

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox") as box:
        controller.delete_aoi(0)

    box.warning.assert_called_once()
    box.question.assert_not_called()
    assert controller.parent.images[0]["areas_of_interest"] == [detection]


def test_delete_adjusts_selection_and_tells_gallery(controller):
    _deletable_controller(controller, [_aoi(user_created=True), _aoi(contour=[[0, 0]])])
    controller.selected_aoi_index = 1

    with patch("core.controllers.images.viewer.aoi.AOIController.QMessageBox") as box:
        box.Yes, box.No = 1, 2
        box.question.return_value = box.Yes
        controller.delete_aoi(0)

    assert controller.selected_aoi_index == 0
    controller.parent.gallery_controller.notify_aois_structure_changed.assert_called_once()


def test_flag_toggle_tells_gallery_flags_changed(controller):
    aoi = _aoi()
    controller.parent.images = [{"areas_of_interest": [aoi]}]
    controller.parent.current_image = 0

    controller.toggle_aoi_flag_by_index(0)

    assert aoi["flagged"] is True
    assert controller.flagged_aois == {0: {0}}
    controller.parent.gallery_controller.notify_aoi_flags_changed.assert_called_once()
    controller.parent.gallery_controller.notify_aois_structure_changed.assert_not_called()


def test_gallery_notification_failure_does_not_break_the_flag_toggle(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.gallery_controller.notify_aoi_flags_changed.side_effect = RuntimeError("boom")

    controller.toggle_aoi_flag_by_index(0)

    assert controller.flagged_aois == {0: {0}}


# ---------------------------------------------------------------------------
# The selection is an index into ONE image's AOIs
# ---------------------------------------------------------------------------

def _two_image_parent(controller):
    controller.parent.images = [
        {"areas_of_interest": [_aoi(), _aoi(), _aoi()]},
        {"areas_of_interest": [_aoi(), _aoi(), _aoi()]},
    ]
    controller.parent.current_image = 0
    return controller


def test_selection_made_on_another_image_is_dropped(controller):
    _two_image_parent(controller)
    controller.select_aoi(2, 2)
    assert controller.selected_aoi_index == 2

    # Next image: position 2 there is a different AOI.
    controller.parent.current_image = 1
    controller.parent.gps_map_controller.update_aoi_on_map.reset_mock()
    controller.load_areas_of_interest(None, controller.parent.images[1]["areas_of_interest"])

    assert controller.selected_aoi_index == -1
    assert controller.get_selected_aoi() is None
    controller.parent.gps_map_controller.update_aoi_on_map.assert_called_once()


def test_selection_survives_a_reload_of_the_same_image(controller):
    _two_image_parent(controller)
    controller.select_aoi(1, 1)

    controller.load_areas_of_interest(None, controller.parent.images[0]["areas_of_interest"])

    assert controller.selected_aoi_index == 1


def test_selecting_on_the_new_image_is_kept(controller):
    # Gallery click / "go to AOI": the image changes and the AOI is selected
    # as part of the same action.
    _two_image_parent(controller)
    controller.select_aoi(0, 0)
    controller.parent.current_image = 1
    controller.select_aoi(2, 2)

    controller.load_areas_of_interest(None, controller.parent.images[1]["areas_of_interest"])

    assert controller.selected_aoi_index == 2


def test_select_defers_scroll_while_the_list_is_still_building(controller):
    _two_image_parent(controller)
    rows = [MagicMock(), MagicMock(), MagicMock()]
    controller.ui_component.get_aoi_containers.return_value = rows
    controller.ui_component.is_building.return_value = True

    controller.select_aoi(1, 1)

    controller.ui_component.request_reveal_selection.assert_called_once()
    controller.ui_component.scroll_to_aoi.assert_not_called()


def test_select_asks_for_reveal_when_the_row_is_not_built_yet(controller):
    _two_image_parent(controller)
    controller.ui_component.get_aoi_containers.return_value = []  # batch not there yet

    controller.select_aoi(2, 2)

    controller.ui_component.request_reveal_selection.assert_called_once()


def test_select_scrolls_immediately_when_the_list_is_complete(controller):
    _two_image_parent(controller)
    rows = [MagicMock(), MagicMock(), MagicMock()]
    controller.ui_component.get_aoi_containers.return_value = rows
    controller.ui_component.is_building.return_value = False

    controller.select_aoi(1, 1)

    controller.ui_component.scroll_to_aoi.assert_called_once_with(1)
    controller.ui_component.request_reveal_selection.assert_not_called()


# ---------------------------------------------------------------------------
# Sort combo (wired to QComboBox.activated in Viewer._setupViewer)
# ---------------------------------------------------------------------------

@pytest.fixture
def sort_combo(qtbot):
    """A controller driving a real QComboBox, wired the way the viewer wires it."""
    from PySide6.QtWidgets import QComboBox
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = _mock_parent()
        combo = QComboBox()
        qtbot.addWidget(combo)
        parent.aoiSortComboBox = combo
        controller = AOIController(parent)
    combo.activated.connect(controller.on_sort_combo_changed)
    return controller, combo


def _choose(combo, key):
    """Pick the entry with the given stable key, as a user would."""
    index = combo.findData(key)
    assert index >= 0, key
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def test_sort_combo_entries_carry_stable_keys(sort_combo):
    _, combo = sort_combo
    keys = [combo.itemData(i) for i in range(combo.count())]
    assert keys == [None, 'area_asc', 'area_desc', 'confidence_desc', 'confidence_asc',
                    'temperature_asc', 'temperature_desc', 'color', 'x', 'y']


def test_sort_combo_keyboard_choice_applies_the_sort(sort_combo, qtbot):
    from PySide6.QtCore import Qt
    controller, combo = sort_combo

    qtbot.keyClick(combo, Qt.Key_Down)  # Default -> Pixel Area (Smallest First)

    assert combo.currentData() == 'area_asc'
    assert controller.sort_method == 'area_asc'
    controller.parent.gallery_controller.set_sort_method.assert_called_once_with('area_asc', None)


def test_sort_combo_color_target_can_be_picked_again(sort_combo):
    controller, combo = sort_combo
    controller._show_color_picker_for_sort = MagicMock(side_effect=[30, 200])

    _choose(combo, 'color')
    assert controller.sort_color_hue == 30

    # "Color" is already the current entry; choosing it again must reopen
    # the picker so a different target colour can be set.
    _choose(combo, 'color')

    assert controller._show_color_picker_for_sort.call_count == 2
    assert controller.sort_method == 'color'
    assert controller.sort_color_hue == 200


def test_sort_combo_cancelled_color_pick_does_not_resort(sort_combo):
    controller, combo = sort_combo
    _choose(combo, 'area_desc')
    controller.ui_component.refresh_aoi_display.reset_mock()
    controller.parent.gallery_controller.set_sort_method.reset_mock()
    controller._show_color_picker_for_sort = MagicMock(return_value=None)

    _choose(combo, 'color')

    # The combo goes back to the sort still in effect, and nothing is redone.
    assert combo.currentData() == 'area_desc'
    assert controller.sort_method == 'area_desc'
    controller.ui_component.refresh_aoi_display.assert_not_called()
    controller.parent.gallery_controller.set_sort_method.assert_not_called()


def test_sort_combo_change_made_by_code_is_not_a_user_choice(sort_combo):
    controller, combo = sort_combo

    combo.setCurrentIndex(combo.findData('x'))

    assert controller.sort_method is None
    controller.parent.gallery_controller.set_sort_method.assert_not_called()


# ---------------------------------------------------------------------------
# Filter dialog: the heatmap keeps the grid resolution the user chose
# ---------------------------------------------------------------------------

def test_open_filter_dialog_computes_heatmap_at_current_grid_size(controller):
    heatmap = controller.parent.gallery_controller.heatmap_service
    heatmap.is_valid.return_value = False
    heatmap.grid_size = 400
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]

    with patch("core.controllers.images.viewer.aoi.AOIController.AOIFilterDialog") as dialog_cls:
        dialog_cls.return_value.exec.return_value = False
        controller.open_filter_dialog()

    heatmap.compute_heatmap.assert_called_once_with(controller.parent.images, gridSize=400)
