# HeatmapViewerDialog.py
# Modal dialog for viewing the AOI detection density heatmap with interactive threshold.

import cv2
import numpy as np
from PySide6.QtWidgets import QDialog, QButtonGroup
from PySide6.QtGui import QImage, QPixmap

from core.views.images.viewer.ui.HeatmapViewerDialog_ui import Ui_HeatmapViewerDialog
from helpers.TranslationMixin import TranslationMixin


class HeatmapViewerDialog(TranslationMixin, QDialog, Ui_HeatmapViewerDialog):
    """Modal dialog showing the AOI detection density heatmap with interactive threshold.

    The grid resolution chosen here is the one the hot-zone filter uses: the
    dialog recomputes the shared ``HeatmapService`` rather than a private
    copy, so what the operator sees is what the filter applies.
    """

    DISPLAY_SIZE = 700
    GRID_SIZES = (100, 200, 400)

    def __init__(self, parent, heatmapService, currentThreshold=75, currentGridSize=200):
        """Initialize the heatmap viewer dialog.

        Args:
                parent: Parent widget.
                heatmapService: HeatmapService instance with computed heatmap data.
                currentThreshold: Hot-zone threshold, percent of peak density (0-100).
                currentGridSize: Current grid resolution.
        """
        super().__init__(parent)
        self.setupUi(self)
        self.heatmapService = heatmapService
        self.threshold = int(currentThreshold)
        self.gridSize = int(currentGridSize)

        # Button ids carry the grid size, which .ui files cannot express.
        self.resButtonGroup = QButtonGroup(self)
        for radio, size in zip((self.lowRadio, self.medRadio, self.highRadio), self.GRID_SIZES):
            self.resButtonGroup.addButton(radio, size)
        if self.gridSize <= self.GRID_SIZES[0]:
            self.lowRadio.setChecked(True)
        elif self.gridSize >= self.GRID_SIZES[-1]:
            self.highRadio.setChecked(True)
        else:
            self.medRadio.setChecked(True)

        self.thresholdSlider.setValue(self.threshold)
        self.thresholdLabel.setText(f"{self.threshold}%")

        self.thresholdSlider.valueChanged.connect(self._onThresholdChanged)
        self.resButtonGroup.idClicked.connect(self._onGridResolutionChanged)
        self.closeButton.clicked.connect(self.accept)

        self._renderHeatmap()

    def _onThresholdChanged(self, value):
        """Handle threshold slider changes."""
        self.threshold = value
        self.thresholdLabel.setText(f"{value}%")
        self._renderHeatmap()

    def _onGridResolutionChanged(self, gridSize):
        """Rebuild the shared heatmap at the chosen resolution and redraw."""
        self.gridSize = gridSize
        self.heatmapService.recompute(gridSize)
        self._renderHeatmap()

    def _renderHeatmap(self):
        """Render the heatmap image with current threshold overlay."""
        if not self.heatmapService.is_valid():
            self.imageLabel.setText(self.tr("No heatmap data available"))
            self.statsLabel.clear()
            return

        heatmapImg, stats = self.heatmapService.generate_heatmap_image(threshold=self.threshold)

        # Scale up to display size
        displayImg = cv2.resize(heatmapImg, (self.DISPLAY_SIZE, self.DISPLAY_SIZE),
                                interpolation=cv2.INTER_LINEAR)

        # Add center crosshair
        center = self.DISPLAY_SIZE // 2
        crossColor = (200, 200, 200)
        cv2.line(displayImg, (center - 20, center), (center + 20, center), crossColor, 1)
        cv2.line(displayImg, (center, center - 20), (center, center + 20), crossColor, 1)

        # Build color bar on the right: top is the peak density, bottom zero.
        barWidth = 30
        barHeight = self.DISPLAY_SIZE - 40
        barTop = 20
        gradient = np.linspace(255, 0, barHeight).astype(np.uint8)
        gradient = np.tile(gradient.reshape(-1, 1), (1, barWidth))
        colorBar = cv2.applyColorMap(gradient, cv2.COLORMAP_JET)

        # Mark the hot-zone cutoff where it actually sits on the scale: the
        # threshold is a share of the peak but never below the minimum
        # hot-zone density, so the slider value alone would misplace it.
        cutoffRow = int(round(barHeight * (1.0 - self.heatmapService.get_cutoff_fraction(self.threshold))))
        cutoffRow = max(0, min(barHeight - 1, cutoffRow))
        colorBar[cutoffRow:] = np.array([40, 40, 40], dtype=np.uint8)
        cv2.line(colorBar, (0, cutoffRow), (barWidth, cutoffRow), (255, 255, 255), 2)

        # Compose final image with color bar
        padding = 10
        totalWidth = self.DISPLAY_SIZE + padding + barWidth + padding
        canvas = np.zeros((self.DISPLAY_SIZE, totalWidth, 3), dtype=np.uint8)
        canvas[:] = (40, 40, 40)
        canvas[:, :self.DISPLAY_SIZE] = displayImg
        cbLeft = self.DISPLAY_SIZE + padding
        canvas[barTop:barTop + barHeight, cbLeft:cbLeft + barWidth] = colorBar

        # Draw border around heatmap
        cv2.rectangle(canvas, (0, 0), (self.DISPLAY_SIZE - 1, self.DISPLAY_SIZE - 1),
                      (180, 180, 180), 1)

        # Convert BGR to RGB for Qt; copy so the pixmap does not borrow numpy memory.
        rgbImg = np.ascontiguousarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
        h, w, ch = rgbImg.shape
        qImg = QImage(rgbImg.data, w, h, ch * w, QImage.Format_RGB888).copy()
        self.imageLabel.setPixmap(QPixmap.fromImage(qImg))

        self.statsLabel.setText(self._statsText(stats))

    def _statsText(self, stats):
        """Translated one-line summary of the heatmap and the current cutoff."""
        plottedAois = stats['totalAois'] - stats['skippedAois']
        cutoff = self.heatmapService.get_threshold_cutoff(self.threshold) or 0.0
        text = self.tr(
            "Images: {images}  |  AOIs plotted: {plotted} of {total}  |  Grid: {grid}×{grid}  |  "
            "Peak: {peak} detections  |  Hot-zone cutoff: {cutoff} detections"
        ).format(images=stats['totalImages'], plotted=plottedAois, total=stats['totalAois'],
                 grid=stats['gridSize'], peak=f"{stats.get('peakDensity', 0.0):.1f}",
                 cutoff=f"{cutoff:.1f}")
        if not self.heatmapService.has_hot_zones(self.threshold):
            text += "\n" + self.tr("No position reaches the cutoff: nothing is a hot zone at this threshold.")
        return text

    def get_threshold(self):
        """Get the current threshold value.

        Returns:
                int: Threshold, percent of peak density (0-100).
        """
        return self.threshold

    def get_grid_size(self):
        """Get the current grid resolution.

        Returns:
                int: Grid resolution.
        """
        return self.gridSize
