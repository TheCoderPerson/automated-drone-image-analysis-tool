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


def test_sort_by_confidence_puts_missing_first_asc(controller):
    # No confidence -> -1 -> goes first in asc order
    aois = [_aoi(confidence=0.5), _aoi()]
    controller.sort_method = "confidence_asc"
    result = controller.sort_aois_with_indices(aois)
    # Missing confidence AOI (treated as -1) goes first
    assert result[0][1].get("confidence") is None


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
# Which AOIs may be deleted
# ---------------------------------------------------------------------------

def _algorithm_aoi(**extra):
    """An algorithm detection as it reloads from a result file when it is
    larger than 100 px: contour kept, per-pixel list not stored."""
    aoi = _aoi(contour=[[40, 40], [60, 40], [60, 60], [40, 60]], area=400)
    aoi.update(extra)
    return aoi


def test_user_created_flag_makes_aoi_deletable(controller):
    assert controller.is_user_created_aoi(_aoi(user_created=True)) is True


def test_large_algorithm_aoi_is_not_user_created(controller):
    """Regression: no 'detected_pixels' was read as "drawn by the reviewer",
    so every detection over 100 px could be deleted after a reload."""
    aoi = _algorithm_aoi()
    assert "detected_pixels" not in aoi
    assert controller.is_user_created_aoi(aoi) is False


@pytest.mark.parametrize("analysis_data", [
    {"detected_pixels": [[1, 1]]},
    {"color_info": {"rgb": (255, 0, 0), "hex": "#ff0000", "hue_degrees": 0}},
    {"confidence": 81.5},
    {"temperature": 36.6},
])
def test_aoi_with_analysis_data_is_not_user_created(controller, analysis_data):
    assert controller.is_user_created_aoi(_aoi(**analysis_data)) is False


def test_legacy_drawn_aoi_without_flag_is_still_deletable(controller):
    """AOIs drawn before the user_created flag existed carry only geometry
    and review fields; they must stay deletable."""
    legacy = _aoi(number=7, flagged=True, user_comment="check this")
    assert controller.is_user_created_aoi(legacy) is True


def _deletion_controller(aois, flagged_aois):
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = _mock_parent(images=[{"areas_of_interest": aois}])
        parent.xml_path = "results.xml"
        parent.xml_service = MagicMock()
        parent.gallery_controller = MagicMock()
        ctrl = AOIController(parent)
    ctrl.flagged_aois = flagged_aois
    return ctrl


def test_delete_refuses_algorithm_aoi():
    from PySide6.QtWidgets import QMessageBox
    aois = [_algorithm_aoi()]
    ctrl = _deletion_controller(aois, {})

    with patch.object(QMessageBox, "warning") as warning, patch.object(QMessageBox, "question") as question:
        ctrl.delete_aoi(0)

    warning.assert_called_once()
    question.assert_not_called()
    assert len(aois) == 1
    ctrl.parent.gallery_controller.invalidate_data.assert_not_called()


def test_delete_unflagged_aoi_keeps_later_flags_on_their_aois():
    """Regression: the flagged index was only shifted when the deleted AOI was
    itself flagged, so deleting an unflagged AOI moved every later flag onto
    the next AOI down (in the filter and in the PDF/KML/CalTopo exports)."""
    from PySide6.QtWidgets import QMessageBox
    drawn = _aoi(user_created=True, flagged=False)
    detection_a = _algorithm_aoi(flagged=True)
    detection_b = _algorithm_aoi(flagged=False)
    aois = [drawn, detection_a, detection_b]
    ctrl = _deletion_controller(aois, {0: {1}})

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        ctrl.delete_aoi(0)

    assert aois == [detection_a, detection_b]
    assert ctrl.flagged_aois == {0: {0}}
    ctrl.filter_flagged_only = True
    flagged = ctrl.filter_aois_with_indices(list(enumerate(aois)), 0)
    assert [aoi for _, aoi in flagged] == [detection_a]


def test_delete_flagged_aoi_removes_its_flag_and_shifts_the_rest():
    from PySide6.QtWidgets import QMessageBox
    aois = [
        _algorithm_aoi(flagged=True),
        _aoi(user_created=True, flagged=True),
        _algorithm_aoi(flagged=True),
    ]
    ctrl = _deletion_controller(aois, {0: {0, 1, 2}})

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        ctrl.delete_aoi(1)

    assert ctrl.flagged_aois == {0: {0, 1}}


def test_delete_last_flagged_aoi_drops_the_image_entry():
    from PySide6.QtWidgets import QMessageBox
    aois = [_aoi(user_created=True, flagged=True)]
    ctrl = _deletion_controller(aois, {0: {0}})

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        ctrl.delete_aoi(0)

    assert aois == []
    assert ctrl.flagged_aois == {}


def test_delete_declined_changes_nothing():
    from PySide6.QtWidgets import QMessageBox
    aois = [_aoi(user_created=True, flagged=True)]
    ctrl = _deletion_controller(aois, {0: {0}})

    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        ctrl.delete_aoi(0)

    assert len(aois) == 1
    assert ctrl.flagged_aois == {0: {0}}
    ctrl.parent.xml_service.save_xml_file.assert_not_called()


def test_delete_tells_gallery_its_data_is_stale():
    from PySide6.QtWidgets import QMessageBox
    ctrl = _deletion_controller([_aoi(user_created=True)], {})

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        ctrl.delete_aoi(0)

    ctrl.parent.gallery_controller.invalidate_data.assert_called_once_with()
    ctrl.parent.xml_service.save_xml_file.assert_called_once_with("results.xml")


def test_create_aoi_tells_gallery_its_data_is_stale():
    ctrl = _deletion_controller([_algorithm_aoi(number=3)], {})
    ctrl.parent.current_image_array = np.full((100, 100, 3), 90, dtype=np.uint8)

    ctrl.create_aoi_from_circle(50, 50, 10)

    aois = ctrl.parent.images[0]["areas_of_interest"]
    assert len(aois) == 2
    assert aois[1]["user_created"] is True
    assert aois[1]["number"] == 4
    ctrl.parent.gallery_controller.invalidate_data.assert_called_once_with()


def test_initialize_from_xml_replaces_stale_image_numbering(controller):
    """The index is keyed by image position, so it must follow the list."""
    flagged = {"areas_of_interest": [{"flagged": True, "center": (1, 1)}]}
    missing = {"areas_of_interest": [{"flagged": False, "center": (2, 2)}]}
    controller.initialize_from_xml([missing, flagged])
    assert controller.flagged_aois == {1: {0}}

    controller.initialize_from_xml([flagged])  # 'missing' dropped from the list
    assert controller.flagged_aois == {0: {0}}


# ---------------------------------------------------------------------------
# Colour filter: thermal datasets and colourless AOIs
# ---------------------------------------------------------------------------

def _color_service():
    """AOIService stand-in returning each AOI's stored color_info."""
    service = MagicMock()
    service.get_cached_or_representative_color.side_effect = lambda aoi: aoi.get("color_info")
    return service


def _colored(hue, avg_rgb):
    return _aoi(color_info={"rgb": (0, 0, 0), "hex": "#000000", "hue_degrees": hue, "avg_rgb": avg_rgb})


def test_get_aoi_hue_is_none_for_gray_aoi(controller):
    controller._get_aoi_service = MagicMock(return_value=_color_service())
    assert controller.get_aoi_hue(_colored(0, (128, 128, 128))) is None
    assert controller.get_aoi_hue(_colored(0, (210, 15, 15))) == 0


def test_color_filter_for_red_no_longer_matches_gray(controller):
    """Regression: gray/white/black AOIs have hue 0 and counted as red."""
    controller._get_aoi_service = MagicMock(return_value=_color_service())
    red, gray, blue = _colored(0, (210, 15, 15)), _colored(0, (128, 128, 128)), _colored(220, (10, 60, 200))
    items = list(enumerate([red, gray, blue]))
    controller.filter_color_hue = 0
    controller.filter_color_range = 30

    controller.filter_color_mode = "include"
    assert [a for _, a in controller.filter_aois_with_indices(items, 0)] == [red]

    controller.filter_color_mode = "exclude"
    assert [a for _, a in controller.filter_aois_with_indices(items, 0)] == [gray, blue]


def test_color_filter_is_ignored_on_thermal_results():
    """Regression: on thermal results an include-mode colour filter hid every
    AOI in the single-image list (thermal AOIs have no hue here)."""
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        ctrl = AOIController(_mock_parent(is_thermal=True))
    ctrl._get_aoi_service = MagicMock(return_value=_color_service())
    aois = [_colored(0, (210, 15, 15)), _colored(220, (10, 60, 200))]
    ctrl.filter_color_hue = 0
    ctrl.filter_color_range = 30

    for mode in ("include", "exclude"):
        ctrl.filter_color_mode = mode
        assert len(ctrl.filter_aois_with_indices(list(enumerate(aois)), 0)) == 2

    assert ctrl.get_aoi_hue(aois[0]) is None
    assert ctrl.has_active_filters() is False


# ---------------------------------------------------------------------------
# Density (heatmap) filter in the single-image view
# ---------------------------------------------------------------------------

def _density_setup():
    """AOIController + real GalleryController sharing one parent and dataset."""
    cluster = [_aoi(center=(500 + (i % 5) * 4, 400 + (i // 5) * 4)) for i in range(20)]
    lone = [_aoi(center=c) for c in [(60, 60), (940, 60), (60, 740), (940, 740)]]
    parent = _mock_parent(images=[{"width": 1000, "height": 800, "areas_of_interest": cluster + lone}])
    parent.alternative_cache_dir = None
    parent.xml_path = None
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"), \
            patch("core.controllers.images.viewer.gallery.GalleryController.GalleryUIComponent"), \
            patch("core.controllers.images.viewer.gallery.GalleryController.AOIGalleryModel"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        from core.controllers.images.viewer.gallery.GalleryController import GalleryController
        ctrl = AOIController(parent)
        parent.gallery_controller = GalleryController(parent)
    return ctrl, cluster, lone


def test_density_filter_works_before_the_gallery_was_ever_opened():
    """The grid is built on demand; it used to exist only after a gallery load."""
    ctrl, cluster, lone = _density_setup()
    heatmap = ctrl.parent.gallery_controller.heatmap_service
    assert heatmap.is_valid() is False
    items = list(enumerate(cluster + lone))

    ctrl.filter_heatmap_mode = "display"
    ctrl.filter_heatmap_threshold = 0
    shown = [a for _, a in ctrl.filter_aois_with_indices(items, 0)]

    assert heatmap.is_valid() is True
    assert shown == cluster


def test_density_filter_hides_only_part_of_the_cluster_at_default_threshold():
    """Regression: at the default 75 % "Filter Hot Zones" hid every AOI."""
    ctrl, cluster, lone = _density_setup()
    items = list(enumerate(cluster + lone))

    ctrl.filter_heatmap_mode = "filter"
    ctrl.filter_heatmap_threshold = 75
    kept = [a for _, a in ctrl.filter_aois_with_indices(items, 0)]

    assert all(aoi in kept for aoi in lone)
    assert 0 < len(kept) - len(lone) < len(cluster)


def test_density_filter_does_nothing_without_a_usable_heatmap(controller):
    """A gallery controller that cannot provide a grid must not hide AOIs."""
    controller.parent.images = [{"width": 100, "height": 100, "areas_of_interest": []}]
    controller.filter_heatmap_mode = "display"
    aois = [_aoi(), _aoi()]
    assert len(controller.filter_aois_with_indices(list(enumerate(aois)), 0)) == 2


def test_cancelled_filter_dialog_restores_heatmap_grid_size():
    """The heatmap viewer changes the shared grid immediately; Cancel undoes it."""
    ctrl, _, _ = _density_setup()
    heatmap = ctrl.parent.gallery_controller.heatmap_service
    ctrl.set_filters = MagicMock()

    def cancelled_after_changing_resolution(*args, **kwargs):
        dialog = MagicMock()
        dialog.exec.side_effect = lambda: heatmap.set_grid_size(400) or False
        return dialog

    with patch("core.controllers.images.viewer.aoi.AOIController.AOIFilterDialog",
               side_effect=cancelled_after_changing_resolution):
        ctrl.open_filter_dialog()

    assert heatmap.get_grid_size() == 200
    ctrl.set_filters.assert_not_called()


def test_applied_filter_dialog_keeps_heatmap_grid_size():
    ctrl, _, _ = _density_setup()
    heatmap = ctrl.parent.gallery_controller.heatmap_service
    ctrl.set_filters = MagicMock()

    def applied_after_changing_resolution(*args, **kwargs):
        dialog = MagicMock()
        dialog.exec.side_effect = lambda: heatmap.set_grid_size(400) or True
        dialog.get_filters.return_value = {"heatmap_mode": "filter"}
        return dialog

    with patch("core.controllers.images.viewer.aoi.AOIController.AOIFilterDialog",
               side_effect=applied_after_changing_resolution) as dialog_cls:
        ctrl.open_filter_dialog()

    assert heatmap.get_grid_size() == 400
    ctrl.set_filters.assert_called_once_with({"heatmap_mode": "filter"})
    assert dialog_cls.call_args.kwargs["heatmap_available"] is True
    assert dialog_cls.call_args.kwargs["heatmap_service"] is heatmap


# ---------------------------------------------------------------------------
# find_aoi_at_position with overlapping AOIs
# ---------------------------------------------------------------------------

def test_find_aoi_prefers_visible_aoi_over_hidden_one(controller):
    """Regression: with a filtered-out AOI listed first, Shift+F over a
    visible AOI at the same spot reported "hidden" and did nothing."""
    controller.parent.images = [{"areas_of_interest": [
        _aoi(center=(50, 50), radius=10),   # filtered out
        _aoi(center=(52, 50), radius=10),   # visible
    ]}]
    controller.aoi_index_to_visible_index = {1: 0}
    assert controller.find_aoi_at_position(51, 50) == (1, 0)


def test_find_aoi_reports_hidden_only_when_nothing_visible_is_there(controller):
    controller.parent.images = [{"areas_of_interest": [
        _aoi(center=(50, 50), radius=10),
        _aoi(center=(52, 50), radius=10),
    ]}]
    controller.aoi_index_to_visible_index = {}
    assert controller.find_aoi_at_position(51, 50) == (0, -1)


# ---------------------------------------------------------------------------
# Saving flags/comments: failures are reported, not swallowed
# ---------------------------------------------------------------------------

def test_failed_flag_save_is_logged_and_shown(bulk_controller):
    bulk_controller.logger = MagicMock()
    bulk_controller.parent.xml_service.save_xml_file.side_effect = OSError("read-only file system")

    bulk_controller.save_flagged_aoi_to_xml(0, 1, True)

    # The in-memory change stands; the failure is surfaced.
    assert bulk_controller.parent.images[0]["areas_of_interest"][1]["flagged"] is True
    message = bulk_controller.logger.error.call_args.args[0]
    assert "results.xml" in message and "AOI 1 of image 0" in message and "read-only" in message
    bulk_controller.parent.status_controller.show_toast.assert_called_once()


def test_failed_comment_save_is_logged_and_shown(bulk_controller):
    bulk_controller.logger = MagicMock()
    bulk_controller.parent.xml_service.save_xml_file.side_effect = OSError("disk full")

    bulk_controller.save_aoi_comment_to_xml(1, 0, "possible subject")

    assert "comment for AOI 0 of image 1" in bulk_controller.logger.error.call_args.args[0]
    bulk_controller.parent.status_controller.show_toast.assert_called_once()


def test_successful_save_shows_no_error(bulk_controller):
    bulk_controller.logger = MagicMock()

    assert bulk_controller._save_results_file("flag for AOI 0 of image 0") is True

    bulk_controller.parent.xml_service.save_xml_file.assert_called_once_with("results.xml")
    bulk_controller.logger.error.assert_not_called()
    bulk_controller.parent.status_controller.show_toast.assert_not_called()


def test_failed_bulk_save_is_reported_once(bulk_controller):
    bulk_controller.logger = MagicMock()
    bulk_controller.parent.xml_service.save_xml_file.side_effect = OSError("gone")

    applied = bulk_controller.set_aoi_flags_bulk([(0, 0), (0, 1), (1, 0)], True)

    assert applied == 3
    assert bulk_controller.logger.error.call_count == 1
    assert "bulk AOI edits on 2 image(s)" in bulk_controller.logger.error.call_args.args[0]


# ---------------------------------------------------------------------------
# Selection belongs to one image
# ---------------------------------------------------------------------------

def test_selection_is_dropped_when_a_different_image_loads(controller):
    """Regression: the selected index carried over to the next image, so F
    flagged whichever AOI had the same index there."""
    controller.parent.images = [{"areas_of_interest": [_aoi(), _aoi()]}, {"areas_of_interest": [_aoi(), _aoi()]}]
    controller.parent.current_image = 0
    controller.select_aoi(1, -1)
    assert controller.selected_aoi_index == 1

    controller.parent.current_image = 1
    controller.on_image_loading(1)

    assert controller.selected_aoi_index == -1


def test_selection_survives_reload_of_the_same_image(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi(), _aoi()]}]
    controller.parent.current_image = 0
    controller.select_aoi(1, -1)

    controller.on_image_loading(0)

    assert controller.selected_aoi_index == 1


def test_first_image_load_leaves_no_selection(controller):
    controller.on_image_loading(0)
    assert controller.selected_aoi_index == -1


# ---------------------------------------------------------------------------
# Filter-active indicator
# ---------------------------------------------------------------------------

_NO_FILTERS = {
    "flagged_only": False, "color_hue": None, "color_range": None, "color_filter_mode": "include",
    "area_min": None, "area_max": None, "comment_filter": None,
    "temperature_min": None, "temperature_max": None,
    "heatmap_mode": "off", "heatmap_threshold": 75,
    "mask_filter_path": None, "mask_filter_mode": "include",
}


@pytest.mark.parametrize("change", [
    {"flagged_only": True},
    {"color_hue": 120, "color_range": 20},
    {"area_min": 50.0},
    {"area_max": 500.0},
    {"comment_filter": "tent"},
    {"temperature_min": 30.0},
    {"temperature_max": 40.0},
    {"heatmap_mode": "display"},
    {"mask_filter_path": "/tmp/mask.png"},
])
def test_has_active_filters_for_each_filter(controller, change):
    controller.refresh_aoi_display = MagicMock()
    controller.set_filters(dict(_NO_FILTERS))
    assert controller.has_active_filters() is False

    controller.set_filters({**_NO_FILTERS, **change})
    assert controller.has_active_filters() is True


def test_color_hue_without_range_is_not_an_active_filter(controller):
    controller.refresh_aoi_display = MagicMock()
    controller.set_filters({**_NO_FILTERS, "color_hue": 120})
    assert controller.has_active_filters() is False


def test_set_filters_marks_and_unmarks_the_filter_button(controller, qtbot):
    from PySide6.QtWidgets import QToolButton
    from core.controllers.images.viewer.UIStyleController import UIStyleController
    button = QToolButton()
    qtbot.addWidget(button)
    button.setToolTip("Filter AOIs by color and pixel area")
    controller.parent.filterButton = button
    controller.parent.aoi_controller = controller
    controller.parent.ui_style_controller = UIStyleController(controller.parent, "Dark")
    controller.refresh_aoi_display = MagicMock()

    controller.set_filters({**_NO_FILTERS, "flagged_only": True})
    assert button.property("filterActive") is True
    assert "Filters are active" in button.toolTip()

    controller.set_filters(dict(_NO_FILTERS))
    assert button.property("filterActive") is False
    assert button.toolTip() == "Filter AOIs by color and pixel area"


def test_set_filters_still_syncs_to_gallery(controller):
    controller.refresh_aoi_display = MagicMock()
    filters = {**_NO_FILTERS, "area_min": 10.0}
    controller.set_filters(filters)
    controller.parent.gallery_controller.set_filters.assert_called_once_with(filters)


# ---------------------------------------------------------------------------
# Flag toggle keeps a flagged-only gallery in step
# ---------------------------------------------------------------------------

def test_toggle_flag_refreshes_gallery_when_filtering_by_flag(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.gps_map_controller.map_dialog = None
    controller.filter_flagged_only = True

    controller.toggle_aoi_flag_by_index(0)

    controller.parent.gallery_controller.refresh_gallery.assert_called_once_with()


def test_toggle_flag_leaves_gallery_alone_without_flag_filter(controller):
    controller.parent.images = [{"areas_of_interest": [_aoi()]}]
    controller.parent.gps_map_controller.map_dialog = None

    controller.toggle_aoi_flag_by_index(0)

    controller.parent.gallery_controller.refresh_gallery.assert_not_called()
