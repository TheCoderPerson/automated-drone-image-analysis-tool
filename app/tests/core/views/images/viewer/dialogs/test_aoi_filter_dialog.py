"""pytest-qt tests for AOIFilterDialog settings and HeatmapViewerDialog.

Covers what the dialog reports through get_filters(), the checks made before
it will apply, "Clear All Filters", and the thermal / colourless-colour rules.
"""

import pytest
from unittest.mock import patch
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog, QLabel, QMessageBox

from core.services.HeatmapService import HeatmapService
from core.views.images.viewer.dialogs.AOIFilterDialog import AOIFilterDialog
from core.views.images.viewer.dialogs.HeatmapViewerDialog import HeatmapViewerDialog


def _dialog(qtbot, current_filters=None, **kwargs):
    dialog = AOIFilterDialog(None, current_filters, **kwargs)
    qtbot.addWidget(dialog)
    return dialog


def _apply(dialog):
    """Click Apply with the warning box patched; return (accepted, warning mock)."""
    with patch.object(QMessageBox, "warning") as warning:
        dialog.apply_button.click()
    return dialog.result() == QDialog.Accepted, warning


def _label_texts(dialog):
    return [label.text() for label in dialog.findChildren(QLabel)]


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def test_fresh_dialog_reports_no_filters(qtbot):
    dialog = _dialog(qtbot)
    assert dialog.get_filters() == {
        "flagged_only": False,
        "comment_filter": None,
        "color_hue": None,
        "color_range": None,
        "color_filter_mode": "include",
        "area_min": None,
        "area_max": None,
        "temperature_min": None,
        "temperature_max": None,
        "heatmap_mode": "off",
        "heatmap_threshold": 75,
        "mask_filter_path": None,
        "mask_filter_mode": "include",
    }


def test_fresh_dialog_applies_cleanly(qtbot):
    accepted, warning = _apply(_dialog(qtbot))
    assert accepted is True
    warning.assert_not_called()


# ---------------------------------------------------------------------------
# Pixel area
# ---------------------------------------------------------------------------

def test_area_maximum_defaults_to_no_maximum(qtbot):
    """Regression: the maximum was pre-filled with 100,000 px, so enabling
    the filter to set a minimum silently hid every larger AOI."""
    dialog = _dialog(qtbot)
    assert dialog.max_area_spin.value() == 0
    assert dialog.max_area_spin.text() == "No maximum"

    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(50)

    filters = dialog.get_filters()
    assert filters["area_min"] == 50.0
    assert filters["area_max"] is None


def test_area_bounds_above_one_million_are_accepted(qtbot):
    """Regression: the spin boxes stopped at 1,000,000 px."""
    dialog = _dialog(qtbot)
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(2500000)
    dialog.max_area_spin.setValue(40000000)

    filters = dialog.get_filters()
    assert filters["area_min"] == 2500000.0
    assert filters["area_max"] == 40000000.0


def test_area_filter_with_no_bounds_is_reported_as_off(qtbot):
    dialog = _dialog(qtbot)
    dialog.area_filter_enabled.setChecked(True)

    filters = dialog.get_filters()
    assert filters["area_min"] is None and filters["area_max"] is None


def test_area_minimum_above_maximum_is_refused(qtbot):
    dialog = _dialog(qtbot)
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(500)
    dialog.max_area_spin.setValue(100)

    accepted, warning = _apply(dialog)

    assert accepted is False
    assert "minimum pixel area" in warning.call_args.args[2]


def test_area_minimum_with_no_maximum_is_fine(qtbot):
    dialog = _dialog(qtbot)
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(500)

    accepted, warning = _apply(dialog)

    assert accepted is True
    warning.assert_not_called()


def test_existing_area_bounds_are_shown(qtbot):
    dialog = _dialog(qtbot, {"area_min": 25.0, "area_max": 100000.0})
    assert dialog.area_filter_enabled.isChecked() is True
    assert dialog.min_area_spin.value() == 25
    assert dialog.max_area_spin.value() == 100000


# ---------------------------------------------------------------------------
# Filters ticked but given nothing to match
# ---------------------------------------------------------------------------

def test_color_filter_without_a_color_is_refused(qtbot):
    """Regression: accepted silently, then did nothing."""
    dialog = _dialog(qtbot)
    dialog.color_filter_enabled.setChecked(True)

    accepted, warning = _apply(dialog)

    assert accepted is False
    assert "no target color" in warning.call_args.args[2]
    assert dialog.get_filters()["color_range"] is None


def test_mask_filter_without_a_file_is_refused(qtbot):
    dialog = _dialog(qtbot)
    dialog.mask_filter_enabled.setChecked(True)

    accepted, warning = _apply(dialog)

    assert accepted is False
    assert "no mask image" in warning.call_args.args[2]


def test_comment_filter_without_text_is_refused(qtbot):
    dialog = _dialog(qtbot)
    dialog.comment_filter_enabled.setChecked(True)
    dialog.comment_pattern_input.setText("   ")

    accepted, warning = _apply(dialog)

    assert accepted is False
    assert "no text to match" in warning.call_args.args[2]


def test_complete_settings_are_applied(qtbot):
    dialog = _dialog(qtbot)
    dialog.comment_filter_enabled.setChecked(True)
    dialog.comment_pattern_input.setText("tent")
    dialog.color_filter_enabled.setChecked(True)
    dialog.color_hue = 200
    dialog.mask_filter_enabled.setChecked(True)
    dialog.mask_filter_path = "/data/mask.png"

    accepted, warning = _apply(dialog)

    assert accepted is True
    warning.assert_not_called()
    filters = dialog.get_filters()
    assert filters["comment_filter"] == "tent"
    assert filters["color_hue"] == 200 and filters["color_range"] == 30
    assert filters["mask_filter_path"] == "/data/mask.png"


def test_cancel_is_never_blocked_by_validation(qtbot):
    dialog = _dialog(qtbot)
    dialog.color_filter_enabled.setChecked(True)

    with patch.object(QMessageBox, "warning") as warning:
        dialog.cancel_button.click()

    assert dialog.result() == QDialog.Rejected
    warning.assert_not_called()


# ---------------------------------------------------------------------------
# Temperature
# ---------------------------------------------------------------------------

def test_temperature_minimum_above_maximum_is_refused(qtbot):
    dialog = _dialog(qtbot, is_thermal=True)
    dialog.temperature_filter_enabled.setChecked(True)
    dialog.min_temp_spin.setValue(40.0)
    dialog.max_temp_spin.setValue(30.0)

    accepted, warning = _apply(dialog)

    assert accepted is False
    assert "minimum temperature" in warning.call_args.args[2]


def test_fahrenheit_bounds_convert_to_exact_celsius(qtbot):
    """68.0 F is 20 C. Unrounded it came out as 20.000000000000004, which
    excluded an AOI at exactly 20 C from "minimum 68 F"."""
    dialog = _dialog(qtbot, temperature_unit="F", is_thermal=True)
    dialog.temperature_filter_enabled.setChecked(True)
    dialog.min_temp_spin.setValue(68.0)
    dialog.max_temp_spin.setValue(98.6)

    filters = dialog.get_filters()

    assert filters["temperature_min"] == 20.0
    assert filters["temperature_max"] == 37.0


def test_celsius_bounds_shown_in_fahrenheit(qtbot):
    dialog = _dialog(qtbot, {"temperature_min": 20.0, "temperature_max": 37.0},
                     temperature_unit="F", is_thermal=True)
    assert dialog.min_temp_spin.value() == pytest.approx(68.0)
    assert dialog.max_temp_spin.value() == pytest.approx(98.6)


def test_temperature_labels_name_the_unit(qtbot):
    texts = _label_texts(_dialog(qtbot, temperature_unit="F", is_thermal=True))
    assert "Minimum Temperature (F):" in texts
    assert "Maximum Temperature (F):" in texts


def test_temperature_filter_unavailable_without_thermal_data(qtbot):
    dialog = _dialog(qtbot, is_thermal=False)
    assert dialog.temperature_filter_enabled.isEnabled() is False
    assert dialog.color_filter_enabled.isEnabled() is True


# ---------------------------------------------------------------------------
# Colour: thermal results and colourless picks
# ---------------------------------------------------------------------------

def test_color_filter_not_offered_on_thermal_results(qtbot):
    """Thermal AOIs have no hue in either AOI view, so the option is off."""
    dialog = _dialog(qtbot, {"color_hue": 120, "color_range": 20}, is_thermal=True)

    assert dialog.color_filter_enabled.isEnabled() is False
    assert dialog.color_filter_enabled.isChecked() is False
    assert dialog.color_button.isEnabled() is False
    assert "Color filtering unavailable (thermal data)" in _label_texts(dialog)
    filters = dialog.get_filters()
    assert filters["color_hue"] is None and filters["color_range"] is None


@pytest.mark.parametrize("picked", [QColor(128, 128, 128), QColor(255, 255, 255), QColor(0, 0, 0)])
def test_picking_gray_white_or_black_does_not_become_red(qtbot, picked):
    """Regression: a colourless pick was stored as hue 0, a filter for red."""
    dialog = _dialog(qtbot)

    with patch.object(QColorDialog, "getColor", return_value=picked), \
            patch.object(QMessageBox, "warning") as warning:
        dialog.select_color()

    warning.assert_called_once()
    assert dialog.color_hue is None
    assert dialog.hue_label.text() == "No color selected"


def test_colorless_pick_keeps_the_previous_color(qtbot):
    dialog = _dialog(qtbot, {"color_hue": 210, "color_range": 25})

    with patch.object(QColorDialog, "getColor", return_value=QColor(90, 90, 90)), \
            patch.object(QMessageBox, "warning"):
        dialog.select_color()

    assert dialog.color_hue == 210


def test_picking_a_color_sets_its_hue(qtbot):
    dialog = _dialog(qtbot)

    with patch.object(QColorDialog, "getColor", return_value=QColor(0, 0, 255)), \
            patch.object(QMessageBox, "warning") as warning:
        dialog.select_color()

    warning.assert_not_called()
    assert dialog.color_hue == 240
    assert dialog.hue_label.text() == "Hue: 240°"


def test_true_red_can_still_be_picked(qtbot):
    dialog = _dialog(qtbot)

    with patch.object(QColorDialog, "getColor", return_value=QColor(255, 0, 0)), \
            patch.object(QMessageBox, "warning") as warning:
        dialog.select_color()

    warning.assert_not_called()
    assert dialog.color_hue == 0


# ---------------------------------------------------------------------------
# Clear All Filters
# ---------------------------------------------------------------------------

def test_clear_all_resets_values_not_just_checkboxes(qtbot):
    """Regression: the range, area and temperature values stayed behind in
    the disabled controls and came back when the filter was re-enabled."""
    dialog = _dialog(qtbot, {
        "flagged_only": True,
        "comment_filter": "tent",
        "color_hue": 120, "color_range": 95, "color_filter_mode": "exclude",
        "area_min": 400.0, "area_max": 9000.0,
        "temperature_min": 5.0, "temperature_max": 45.0,
        "heatmap_mode": "display", "heatmap_threshold": 40,
        "mask_filter_path": "/data/mask.png", "mask_filter_mode": "exclude",
    }, is_thermal=True, heatmap_available=True)

    dialog.clear_button.click()

    assert dialog.range_slider.value() == 30
    assert dialog.range_value_label.text() == "30°"
    assert dialog.min_area_spin.value() == 0
    assert dialog.max_area_spin.text() == "No maximum"
    assert dialog.min_temp_spin.value() == -50
    assert dialog.max_temp_spin.value() == 200
    assert dialog.heatmap_threshold_slider.value() == 75
    assert dialog.get_filters() == _dialog(qtbot, is_thermal=True, heatmap_available=True).get_filters()

    # Re-enabling starts from the defaults, not the cleared values.
    dialog.area_filter_enabled.setChecked(True)
    dialog.temperature_filter_enabled.setChecked(True)
    filters = dialog.get_filters()
    assert filters["area_min"] is None and filters["area_max"] is None
    assert filters["temperature_min"] == -50 and filters["temperature_max"] == 200


def test_clear_all_uses_fahrenheit_defaults(qtbot):
    dialog = _dialog(qtbot, {"temperature_min": 5.0, "temperature_max": 45.0},
                     temperature_unit="F", is_thermal=True)

    dialog.clear_button.click()

    assert dialog.min_temp_spin.value() == -58
    assert dialog.max_temp_spin.value() == 392


# ---------------------------------------------------------------------------
# Round trip and density text
# ---------------------------------------------------------------------------

def test_filters_round_trip_through_a_reopened_dialog(qtbot):
    """What Apply reports is what the next dialog shows and reports again."""
    settings = {
        "flagged_only": True,
        "comment_filter": "tent",
        "color_hue": 120, "color_range": 45, "color_filter_mode": "exclude",
        "area_min": 400.0, "area_max": 9000.0,
        "temperature_min": 5.0, "temperature_max": 45.0,
        "heatmap_mode": "filter", "heatmap_threshold": 60,
        "mask_filter_path": "/data/mask.png", "mask_filter_mode": "exclude",
    }
    # Non-thermal for the colour part, thermal for the temperature part.
    color_dialog = _dialog(qtbot, settings, heatmap_available=True)
    reported = color_dialog.get_filters()
    assert {k: reported[k] for k in settings if not k.startswith("temperature")} == \
        {k: v for k, v in settings.items() if not k.startswith("temperature")}

    thermal_dialog = _dialog(qtbot, settings, is_thermal=True, heatmap_available=True)
    reported = thermal_dialog.get_filters()
    assert reported["temperature_min"] == 5.0 and reported["temperature_max"] == 45.0


def test_missing_optional_settings_fall_back_to_defaults(qtbot):
    """Callers may pass None for the range/threshold of an unset filter."""
    dialog = _dialog(qtbot, {"color_range": None, "heatmap_threshold": None})
    assert dialog.range_slider.value() == 30
    assert dialog.heatmap_threshold_slider.value() == 75


def test_density_text_explains_the_threshold(qtbot):
    dialog = _dialog(qtbot, {"heatmap_mode": "filter", "heatmap_threshold": 75}, heatmap_available=True)
    text = dialog.heatmap_info_label.text()
    assert "25%" in text and "hidden" in text
    assert "no other detection nearby" in text

    dialog.heatmap_threshold_slider.setValue(40)
    assert "60%" in dialog.heatmap_info_label.text()

    dialog.heatmap_display_radio.click()
    assert "shown" in dialog.heatmap_info_label.text()

    dialog.heatmap_off_radio.click()
    assert dialog.heatmap_info_label.text() == "Heatmap spatial filtering is disabled"


# ---------------------------------------------------------------------------
# Heatmap viewer
# ---------------------------------------------------------------------------

@pytest.fixture
def heatmap_service():
    cluster = [{"center": (500 + (i % 5) * 4, 400 + (i // 5) * 4)} for i in range(20)]
    lone = [{"center": (60, 60)}, {"center": (940, 740)}]
    service = HeatmapService()
    service.compute_heatmap([{"width": 1000, "height": 800, "areas_of_interest": cluster + lone}])
    return service


def test_heatmap_viewer_renders_and_reports_stats(qtbot, heatmap_service):
    viewer = HeatmapViewerDialog(None, heatmap_service, currentThreshold=75, currentGridSize=200)
    qtbot.addWidget(viewer)

    assert viewer.imageLabel.pixmap().isNull() is False
    assert viewer.statsLabel.text() == "Images: 1  |  AOIs: 22/22  |  Grid: 200x200"


def test_heatmap_viewer_resolution_change_updates_shared_service(qtbot, heatmap_service):
    viewer = HeatmapViewerDialog(None, heatmap_service, currentThreshold=75, currentGridSize=200)
    qtbot.addWidget(viewer)

    viewer.lowRadio.click()

    assert viewer.get_grid_size() == 100
    assert heatmap_service.get_grid_size() == 100
    assert "Grid: 100x100" in viewer.statsLabel.text()
    # ...and a later recompute keeps it (it used to snap back to 200).
    heatmap_service.compute_heatmap(heatmap_service._lastImages)
    assert heatmap_service.get_grid_size() == 100


def test_filter_dialog_passes_current_grid_size_to_the_viewer(qtbot, heatmap_service):
    heatmap_service.set_grid_size(400)
    dialog = _dialog(qtbot, heatmap_available=True, heatmap_service=heatmap_service)

    with patch("core.views.images.viewer.dialogs.HeatmapViewerDialog.HeatmapViewerDialog") as viewer_cls:
        viewer_cls.return_value.exec.return_value = True
        viewer_cls.return_value.get_threshold.return_value = 55
        dialog.open_heatmap_viewer()

    assert viewer_cls.call_args.kwargs["currentGridSize"] == 400
    assert dialog.heatmap_threshold == 55
    assert dialog.heatmap_threshold_slider.value() == 55
