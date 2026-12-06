"""
PixelHighlightDialog - Color and opacity of the Show Pixels of Interest overlay.

Opened from the viewer by right-clicking the Show Pixels of Interest button.
It stays open beside the image so the reviewer can see each change as they
make it. The dialog only reports what was chosen: PixelHighlightController
stores the preference and redraws the image.
"""

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog

from core.services.image.ImageHighlightService import (
    DEFAULT_PIXEL_HIGHLIGHT_OPACITY,
    MAX_PIXEL_HIGHLIGHT_OPACITY,
    MIN_PIXEL_HIGHLIGHT_OPACITY,
    normalize_pixel_highlight_opacity,
)
from core.views.images.viewer.ui.PixelHighlightDialog_ui import Ui_PixelHighlightDialog
from helpers.ColorUtils import ColorUtils, DEFAULT_IDENTIFIER_COLOR
from helpers.TranslationMixin import TranslationMixin


class PixelHighlightDialog(TranslationMixin, QDialog, Ui_PixelHighlightDialog):
    """Lets the reviewer pick the highlight color and how strongly it covers the photo."""

    # (r, g, b) the reviewer picked, or None for "use the analysis color".
    colorChosen = Signal(object)
    # Opacity in percent.
    opacityChanged = Signal(int)

    def __init__(self, parent=None):
        """
        Args:
            parent: Parent widget (the viewer).
        """
        super().__init__(parent)
        self.setupUi(self)
        self._apply_translations()

        self._color = None
        self._analysis_color = DEFAULT_IDENTIFIER_COLOR

        self.opacitySlider.setRange(MIN_PIXEL_HIGHLIGHT_OPACITY, MAX_PIXEL_HIGHLIGHT_OPACITY)
        self.opacitySpinBox.setRange(MIN_PIXEL_HIGHLIGHT_OPACITY, MAX_PIXEL_HIGHLIGHT_OPACITY)
        self._set_opacity_widgets(DEFAULT_PIXEL_HIGHLIGHT_OPACITY)

        self.colorButton.clicked.connect(self._choose_color)
        self.useAnalysisColorButton.clicked.connect(self._use_analysis_color)
        # The slider drives the spin box, and the spin box reports the value,
        # so a change from either control is announced exactly once.
        self.opacitySlider.valueChanged.connect(self.opacitySpinBox.setValue)
        self.opacitySpinBox.valueChanged.connect(self._on_opacity_changed)

        self._update_color_widgets()

    def set_values(self, color, opacity, analysis_color):
        """Show the stored preference without announcing it as a change.

        Args:
            color: The reviewer's highlight color, or None when they have not
                chosen one and the analysis color is used.
            opacity: Highlight opacity in percent.
            analysis_color: The color the open analysis was run with, shown
                while no color has been chosen.
        """
        self._color = ColorUtils.normalize_rgb(color)
        self._analysis_color = ColorUtils.normalize_rgb(analysis_color) or DEFAULT_IDENTIFIER_COLOR
        self._set_opacity_widgets(normalize_pixel_highlight_opacity(opacity))
        self._update_color_widgets()

    def color(self):
        """The color the reviewer chose, or None when the analysis color is used."""
        return self._color

    def opacity(self):
        """The opacity shown, in percent."""
        return self.opacitySpinBox.value()

    def _set_opacity_widgets(self, opacity):
        """Move both opacity controls without emitting opacityChanged."""
        for widget in (self.opacitySlider, self.opacitySpinBox):
            blocked = widget.blockSignals(True)
            widget.setValue(opacity)
            widget.blockSignals(blocked)

    def _on_opacity_changed(self, value):
        """Keep the slider in step with the spin box and report the new opacity."""
        blocked = self.opacitySlider.blockSignals(True)
        self.opacitySlider.setValue(value)
        self.opacitySlider.blockSignals(blocked)
        self.opacityChanged.emit(value)

    def _choose_color(self):
        """Ask for a highlight color, starting from the one in use."""
        chosen = QColorDialog.getColor(
            QColor(*(self._color or self._analysis_color)),
            self,
            self.tr("Select Pixel Highlight Color")
        )
        if not chosen.isValid():
            return
        self._color = (chosen.red(), chosen.green(), chosen.blue())
        self._update_color_widgets()
        self.colorChosen.emit(self._color)

    def _use_analysis_color(self):
        """Go back to highlighting in the color the analysis was run with."""
        if self._color is None:
            return
        self._color = None
        self._update_color_widgets()
        self.colorChosen.emit(None)

    def _update_color_widgets(self):
        """Paint the swatch with the color in use and say where it comes from."""
        red, green, blue = self._color or self._analysis_color
        self.colorButton.setStyleSheet(
            f"background-color: rgb({red}, {green}, {blue}); border: 1px solid #808080;")
        # Nothing to go back to while the analysis color is already in use.
        self.useAnalysisColorButton.setEnabled(self._color is not None)
        if self._color is None:
            self.colorButton.setToolTip(self.tr(
                "Using the color this analysis was run with. Click to choose a different color."))
        else:
            self.colorButton.setToolTip(self.tr(
                "Choose the color that pixels of interest are highlighted in."))
