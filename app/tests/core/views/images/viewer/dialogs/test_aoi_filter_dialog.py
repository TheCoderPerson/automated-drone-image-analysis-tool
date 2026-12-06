"""AOIFilterDialog: what the operator ticks is what gets applied."""

from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from core.services.HeatmapService import HeatmapService
from core.views.images.viewer.dialogs.AOIFilterDialog import AOIFilterDialog
from core.views.images.viewer.dialogs.HeatmapViewerDialog import HeatmapViewerDialog

DIALOG = 'core.views.images.viewer.dialogs.AOIFilterDialog'


@pytest.fixture
def make_dialog(qtbot):
    def make(*args, **kwargs):
        dialog = AOIFilterDialog(None, *args, **kwargs)
        qtbot.addWidget(dialog)
        return dialog
    return make


@pytest.fixture
def mask_file(tmp_path):
    path = tmp_path / 'mask.png'
    cv2.imwrite(str(path), np.full((4, 4), 255, dtype=np.uint8))
    return str(path)


def _heatmap(points_per_position):
    """A HeatmapService over 1000x1000 images, ``n`` repeats at each listed position."""
    images = []
    for center, repeats in points_per_position:
        for _ in range(repeats):
            images.append({'width': 1000, 'height': 1000, 'areas_of_interest': [{'center': center}]})
    service = HeatmapService()
    service.compute_heatmap(images)
    return service


# ----------------------------------------------------------------------
# Defaults and round trip
# ----------------------------------------------------------------------

def test_a_fresh_dialog_applies_nothing(make_dialog):
    filters = make_dialog().get_filters()
    assert filters['flagged_only'] is False
    assert filters['comment_filter'] is None
    assert filters['color_hue'] is None
    assert filters['area_min'] is None and filters['area_max'] is None
    assert filters['temperature_min'] is None and filters['temperature_max'] is None
    assert filters['heatmap_mode'] == 'off'
    assert filters['mask_filter_path'] is None


def test_settings_round_trip(make_dialog, mask_file):
    current = {
        'flagged_only': True, 'hide_duplicates': True, 'comment_filter': 'red*car',
        'color_hue': 120, 'color_range': 15, 'color_filter_mode': 'exclude',
        'area_min': 20.0, 'area_max': None,
        'heatmap_mode': 'display', 'heatmap_threshold': 60,
        'mask_filter_path': mask_file, 'mask_filter_mode': 'exclude',
    }
    filters = make_dialog(current, heatmap_available=True).get_filters()
    for key, value in current.items():
        assert filters[key] == value, key


def test_temperatures_round_trip_through_fahrenheit(make_dialog):
    dialog = make_dialog({'temperature_min': 30.0, 'temperature_max': None}, temperature_unit='F', is_thermal=True)

    assert dialog.min_temp_spin.value() == pytest.approx(86.0)
    filters = dialog.get_filters()
    assert filters['temperature_min'] == pytest.approx(30.0)
    assert filters['temperature_max'] is None


# ----------------------------------------------------------------------
# Open-ended ranges
# ----------------------------------------------------------------------

def test_area_range_can_be_open_ended(make_dialog):
    dialog = make_dialog()
    dialog.area_min_enabled.setChecked(True)
    dialog.min_area_spin.setValue(50)

    filters = dialog.get_filters()

    assert filters['area_min'] == 50.0
    assert filters['area_max'] is None
    assert dialog.min_area_spin.isEnabled()
    assert not dialog.max_area_spin.isEnabled()


def test_area_spin_boxes_are_not_capped_at_a_small_limit(make_dialog):
    dialog = make_dialog()
    dialog.max_area_spin.setValue(5_000_000)
    assert dialog.max_area_spin.value() == 5_000_000


def test_temperature_range_can_be_open_ended(make_dialog):
    dialog = make_dialog(is_thermal=True)
    dialog.temperature_max_enabled.setChecked(True)
    dialog.max_temp_spin.setValue(40.0)

    filters = dialog.get_filters()

    assert filters['temperature_min'] is None
    assert filters['temperature_max'] == pytest.approx(40.0)


# ----------------------------------------------------------------------
# Validation: a ticked filter must do something
# ----------------------------------------------------------------------

def test_min_above_max_area_is_refused(make_dialog):
    dialog = make_dialog({'area_min': 500.0, 'area_max': 100.0})
    assert 'area' in dialog.validation_error()


def test_min_above_max_temperature_is_refused(make_dialog):
    dialog = make_dialog({'temperature_min': 40.0, 'temperature_max': 30.0}, is_thermal=True)
    assert 'temperature' in dialog.validation_error()


def test_a_ticked_empty_comment_filter_is_refused(make_dialog):
    dialog = make_dialog()
    dialog.comment_filter_enabled.setChecked(True)
    assert dialog.validation_error() is not None


def test_a_ticked_colour_filter_without_a_colour_is_refused(make_dialog):
    dialog = make_dialog()
    dialog.color_filter_enabled.setChecked(True)
    assert dialog.validation_error() is not None


def test_a_ticked_mask_filter_without_a_file_is_refused(make_dialog):
    dialog = make_dialog()
    dialog.mask_filter_enabled.setChecked(True)
    assert dialog.validation_error() is not None


def test_an_unreadable_mask_is_refused(make_dialog, tmp_path):
    dialog = make_dialog({'mask_filter_path': str(tmp_path / 'gone.png')})
    assert 'mask' in dialog.validation_error().lower()


def test_valid_settings_pass(make_dialog, mask_file):
    dialog = make_dialog({'area_min': 10.0, 'area_max': 100.0, 'comment_filter': 'x',
                          'color_hue': 10, 'color_range': 5, 'mask_filter_path': mask_file})
    assert dialog.validation_error() is None


def test_apply_with_an_error_warns_and_stays_open(make_dialog):
    dialog = make_dialog({'area_min': 500.0, 'area_max': 100.0})
    with patch(f'{DIALOG}.QMessageBox') as box:
        dialog.accept()
    box.warning.assert_called_once()
    assert dialog.result() == 0


def test_apply_with_valid_settings_accepts(make_dialog):
    dialog = make_dialog({'area_min': 10.0})
    with patch(f'{DIALOG}.QMessageBox') as box:
        dialog.accept()
    box.warning.assert_not_called()
    assert dialog.result() == 1


# ----------------------------------------------------------------------
# Dataset capabilities
# ----------------------------------------------------------------------

def test_thermal_data_offers_temperature_not_colour(make_dialog):
    dialog = make_dialog({'color_hue': 10, 'color_range': 5}, is_thermal=True)

    assert not dialog.color_filter_enabled.isEnabled()
    assert not dialog.color_filter_enabled.isChecked()
    assert not dialog.color_unavailable_label.isHidden()
    assert dialog.temperature_min_enabled.isEnabled()
    assert dialog.get_filters()['color_hue'] is None


def test_rgb_data_offers_colour_not_temperature(make_dialog):
    dialog = make_dialog({'temperature_min': 10.0}, is_thermal=False)

    assert dialog.color_filter_enabled.isEnabled()
    assert not dialog.temperature_min_enabled.isEnabled()
    assert not dialog.temperature_unavailable_label.isHidden()
    assert dialog.get_filters()['temperature_min'] is None


def test_heatmap_controls_are_off_without_density_data(make_dialog):
    dialog = make_dialog({'heatmap_mode': 'filter'}, heatmap_available=False)

    assert not dialog.heatmap_filter_radio.isEnabled()
    assert dialog.get_filters()['heatmap_mode'] == 'off'
    assert not dialog.heatmap_unavailable_label.isHidden()


def test_missing_dimensions_are_reported(make_dialog):
    dialog = make_dialog(missing_dimensions=3)
    assert not dialog.dimensions_warning_label.isHidden()
    assert '3' in dialog.dimensions_warning_label.text()

    assert make_dialog().dimensions_warning_label.isHidden()


def test_the_dialog_says_when_nothing_is_a_hot_zone(make_dialog):
    lone = _heatmap([((100, 100), 1), ((800, 800), 1)])
    dialog = make_dialog({'heatmap_mode': 'filter', 'heatmap_threshold': 10},
                         heatmap_available=True, heatmap_service=lone)
    assert 'hot zone' in dialog.heatmap_info_label.text()

    repeated = _heatmap([((100, 100), 4)])
    dialog = make_dialog({'heatmap_mode': 'filter', 'heatmap_threshold': 10},
                         heatmap_available=True, heatmap_service=repeated)
    assert 'hot zone' not in dialog.heatmap_info_label.text()


def test_clear_all_filters_resets_everything(make_dialog, mask_file):
    dialog = make_dialog({'flagged_only': True, 'area_min': 10.0, 'color_hue': 10, 'color_range': 5,
                          'mask_filter_path': mask_file}, heatmap_available=True)

    dialog.clear_all_filters()
    filters = dialog.get_filters()

    assert filters['flagged_only'] is False
    assert filters['area_min'] is None
    assert filters['color_hue'] is None
    assert filters['mask_filter_path'] is None


# ----------------------------------------------------------------------
# Heatmap viewer
# ----------------------------------------------------------------------

def test_heatmap_viewer_reports_peak_and_cutoff(qtbot):
    service = _heatmap([((100, 100), 4), ((800, 800), 1)])
    viewer = HeatmapViewerDialog(None, service, currentThreshold=50, currentGridSize=200)
    qtbot.addWidget(viewer)

    text = viewer.statsLabel.text()
    assert 'Peak' in text and 'cutoff' in text
    assert not viewer.imageLabel.pixmap().isNull()


def test_heatmap_viewer_threshold_is_returned(qtbot):
    viewer = HeatmapViewerDialog(None, _heatmap([((100, 100), 3)]), currentThreshold=75)
    qtbot.addWidget(viewer)

    viewer.thresholdSlider.setValue(30)

    assert viewer.get_threshold() == 30
    assert viewer.thresholdLabel.text() == '30%'


def test_heatmap_viewer_grid_change_rebuilds_the_shared_grid(qtbot):
    service = _heatmap([((100, 100), 3)])
    viewer = HeatmapViewerDialog(None, service, currentGridSize=200)
    qtbot.addWidget(viewer)

    viewer.highRadio.click()

    assert service.get_stats()['gridSize'] == 400
    assert viewer.get_grid_size() == 400
    assert service.has_data()


def test_heatmap_viewer_says_when_nothing_is_hot(qtbot):
    viewer = HeatmapViewerDialog(None, _heatmap([((100, 100), 1)]), currentThreshold=0)
    qtbot.addWidget(viewer)
    assert 'nothing is a hot zone' in viewer.statsLabel.text()


def test_heatmap_viewer_without_data(qtbot):
    viewer = HeatmapViewerDialog(None, HeatmapService())
    qtbot.addWidget(viewer)
    assert viewer.imageLabel.text() == 'No heatmap data available'


def test_open_heatmap_viewer_syncs_the_threshold_back(make_dialog):
    service = _heatmap([((100, 100), 3)])
    dialog = make_dialog({'heatmap_mode': 'filter', 'heatmap_threshold': 75},
                         heatmap_available=True, heatmap_service=service)
    viewer = MagicMock()
    viewer.exec.return_value = True
    viewer.get_threshold.return_value = 40
    with patch('core.views.images.viewer.dialogs.HeatmapViewerDialog.HeatmapViewerDialog', return_value=viewer):
        dialog.open_heatmap_viewer()

    assert dialog.get_filters()['heatmap_threshold'] == 40
