"""Tests for AOIFilterDialog validation and limits."""

import pytest
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QDialog

from core.views.images.viewer.dialogs.AOIFilterDialog import AOIFilterDialog

DIALOG_MODULE = "core.views.images.viewer.dialogs.AOIFilterDialog"


@pytest.fixture
def make_dialog(app, qtbot):
    def _make(filters=None, temperature_unit='C', is_thermal=True, heatmap_service=None):
        dialog = AOIFilterDialog(None, filters, temperature_unit, is_thermal,
                                 heatmap_available=True, heatmap_service=heatmap_service)
        qtbot.addWidget(dialog)
        return dialog
    return _make


def _apply(dialog):
    """Press Apply; return the warning shown (None when the dialog closed)."""
    with patch(f"{DIALOG_MODULE}.QMessageBox.warning") as warning:
        dialog.apply_button.click()
    if warning.called:
        return warning.call_args.args[2]
    return None


def test_default_settings_are_valid_and_apply_closes_the_dialog(make_dialog):
    dialog = make_dialog()

    assert dialog.validation_error() is None
    assert _apply(dialog) is None
    assert dialog.result() == QDialog.Accepted


def test_color_filter_without_a_color_is_refused(make_dialog):
    # Used to apply silently as "no colour filter" and untick itself.
    dialog = make_dialog()
    dialog.color_filter_enabled.setChecked(True)

    message = _apply(dialog)

    assert message and "no color is selected" in message
    assert dialog.result() != QDialog.Accepted


def test_color_filter_with_a_color_is_accepted(make_dialog):
    dialog = make_dialog({'color_hue': 120, 'color_range': 20})

    assert _apply(dialog) is None
    assert dialog.get_filters()['color_hue'] == 120


def test_area_minimum_above_maximum_is_refused(make_dialog):
    # Used to apply and hide every AOI.
    dialog = make_dialog()
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(500)
    dialog.max_area_spin.setValue(100)

    message = _apply(dialog)

    assert message and "minimum area" in message
    assert dialog.result() != QDialog.Accepted


def test_area_minimum_equal_to_maximum_is_accepted(make_dialog):
    dialog = make_dialog()
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(250)
    dialog.max_area_spin.setValue(250)

    assert _apply(dialog) is None


def test_temperature_minimum_above_maximum_is_refused(make_dialog):
    dialog = make_dialog()
    dialog.temperature_filter_enabled.setChecked(True)
    dialog.min_temp_spin.setValue(40.0)
    dialog.max_temp_spin.setValue(10.0)

    message = _apply(dialog)

    assert message and "minimum temperature" in message
    assert dialog.result() != QDialog.Accepted


def test_mask_filter_without_an_image_is_refused(make_dialog):
    dialog = make_dialog()
    dialog.mask_filter_enabled.setChecked(True)

    message = _apply(dialog)

    assert message and "no mask image is selected" in message


def test_ranges_of_disabled_filters_are_not_checked(make_dialog):
    dialog = make_dialog()
    dialog.min_area_spin.setValue(500)
    dialog.max_area_spin.setValue(100)
    dialog.min_temp_spin.setValue(40.0)
    dialog.max_temp_spin.setValue(10.0)

    assert dialog.validation_error() is None
    assert _apply(dialog) is None


def test_correcting_the_setting_lets_apply_through(make_dialog):
    dialog = make_dialog()
    dialog.area_filter_enabled.setChecked(True)
    dialog.min_area_spin.setValue(500)
    dialog.max_area_spin.setValue(100)
    assert _apply(dialog) is not None

    dialog.max_area_spin.setValue(900)

    assert _apply(dialog) is None
    assert dialog.result() == QDialog.Accepted
    filters = dialog.get_filters()
    assert (filters['area_min'], filters['area_max']) == (500.0, 900.0)


def test_area_limits_above_one_million_pixels_can_be_entered(make_dialog):
    # A detection covering much of a 20+ MP frame is well over 1,000,000 px;
    # with the old cap such AOIs could never pass an enabled area filter.
    dialog = make_dialog()
    dialog.area_filter_enabled.setChecked(True)

    dialog.max_area_spin.setValue(5_000_000)

    assert dialog.max_area_spin.value() == 5_000_000
    assert dialog.get_filters()['area_max'] == 5_000_000.0


def test_existing_large_area_limit_is_shown_unclipped(make_dialog):
    dialog = make_dialog({'area_min': 1_500_000.0, 'area_max': 2_500_000.0})

    assert dialog.min_area_spin.value() == 1_500_000
    assert dialog.max_area_spin.value() == 2_500_000


def test_selected_hue_is_shown(make_dialog):
    dialog = make_dialog({'color_hue': 120, 'color_range': 20})

    assert dialog.hue_label.text() == "Hue: 120°"


def test_heatmap_viewer_opens_at_the_services_grid_resolution(make_dialog):
    service = MagicMock()
    service.has_data.return_value = True
    service.grid_size = 400
    dialog = make_dialog(heatmap_service=service)

    with patch("core.views.images.viewer.dialogs.HeatmapViewerDialog.HeatmapViewerDialog") as viewer_cls:
        viewer_cls.return_value.exec.return_value = False
        dialog.open_heatmap_viewer()

    assert viewer_cls.call_args.kwargs['currentGridSize'] == 400
