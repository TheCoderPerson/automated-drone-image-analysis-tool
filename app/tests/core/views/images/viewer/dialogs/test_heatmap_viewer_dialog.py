"""Tests for HeatmapViewerDialog's use of the hot zone threshold."""

import pytest
from unittest.mock import MagicMock

from PySide6.QtWidgets import QLabel

from core.services.HeatmapService import HeatmapService
from core.views.images.viewer.dialogs.HeatmapViewerDialog import HeatmapViewerDialog


@pytest.fixture
def service():
    heatmap = HeatmapService()
    centers = [(200, 200)] * 20 + [(800, 800)]
    heatmap.compute_heatmap(
        [{'width': 1000, 'height': 1000, 'areas_of_interest': [{'center': c} for c in centers]}],
        gridSize=100)
    return heatmap


def test_dialog_renders_and_labels_the_threshold_as_share_of_peak(app, qtbot, service):
    dialog = HeatmapViewerDialog(None, service, currentThreshold=75, currentGridSize=100)
    qtbot.addWidget(dialog)

    assert not dialog.imageLabel.pixmap().isNull()
    labels = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Percent of peak density:" in labels
    assert "Percentile:" not in labels


def test_colour_bar_line_is_placed_where_the_threshold_really_is(app, qtbot, service):
    # At 1% the threshold is held at the density of one detection (1/20 of
    # this peak), so the line must not be drawn at 1% of the bar.
    service.get_threshold_fraction = MagicMock(wraps=service.get_threshold_fraction)
    dialog = HeatmapViewerDialog(None, service, currentThreshold=75, currentGridSize=100)
    qtbot.addWidget(dialog)
    service.get_threshold_fraction.reset_mock()

    dialog.thresholdSlider.setValue(1)

    service.get_threshold_fraction.assert_called_with(1)
    assert service.get_threshold_fraction(1) == pytest.approx(1 / 20, rel=1e-6)


def test_changing_grid_resolution_recomputes_and_rerenders(app, qtbot, service):
    dialog = HeatmapViewerDialog(None, service, currentThreshold=75, currentGridSize=100)
    qtbot.addWidget(dialog)

    dialog._onGridResolutionChanged(HeatmapService.GRID_HIGH)

    assert service.grid_size == HeatmapService.GRID_HIGH
    assert not dialog.imageLabel.pixmap().isNull()
