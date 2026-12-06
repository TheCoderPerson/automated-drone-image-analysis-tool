"""AOIFilterDialog - the viewer's AOI filter settings.

Layout lives in resources/views/images/viewer/AOIFilterDialog.ui (CLAUDE.md
2.6); this class holds the behaviour: seeding the controls from the current
filters, enabling what applies to the dataset, refusing settings that would
silently do nothing, and returning the filter dict the AOI controller and
gallery consume (keys are unchanged).
"""

import colorsys
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog, QFileDialog, QMessageBox

from core.services.image.MaskFilterService import MaskFilterService
from core.views.images.viewer.ui.AOIFilterDialog_ui import Ui_AOIFilterDialog
from helpers.TranslationMixin import TranslationMixin

# Largest pixel area the spin boxes accept (QSpinBox is a signed 32-bit int)
MAX_AREA_PX = 2147483647

# Physical limits per display unit: absolute zero, and well above any
# radiometric camera's range.
TEMPERATURE_LIMITS = {'C': (-273.1, 2000.0), 'F': (-459.6, 3632.0)}
# Values the bounds start at when the operator first ticks one
DEFAULT_TEMPERATURE_BOUNDS = {'C': (30.0, 45.0), 'F': (86.0, 113.0)}
DEFAULT_AREA_BOUNDS = (10, 10000)


class AOIFilterDialog(TranslationMixin, QDialog, Ui_AOIFilterDialog):
    """Dialog for the flag, comment, colour, area, temperature, density and mask filters."""

    def __init__(self, parent, current_filters=None, temperature_unit='C', is_thermal=False,
                 heatmap_available=False, heatmap_service=None, missing_dimensions=0):
        """Initialize the filter dialog.

        Args:
            parent: Parent widget
            current_filters: Dict with current filter settings, as returned by
                ``get_filters`` (temperatures in Celsius). Missing keys take
                their "off" values.
            temperature_unit: Temperature unit ('F' or 'C') for display
            is_thermal: Whether the dataset is thermal. Thermal datasets have
                temperatures and no detection colour, so the temperature
                filter is offered and the colour filter is not.
            heatmap_available: Whether density data could be computed
            heatmap_service: HeatmapService instance (for the viewer dialog)
            missing_dimensions: Images with AOIs whose dimensions are unknown;
                their AOIs cannot be density- or mask-filtered.
        """
        super().__init__(parent)
        self.setupUi(self)

        current_filters = current_filters or {}
        self.temperature_unit = 'F' if temperature_unit == 'F' else 'C'
        self.is_thermal = bool(is_thermal)
        self.heatmap_available = bool(heatmap_available)
        self.heatmap_service = heatmap_service
        self.missing_dimensions = int(missing_dimensions or 0)

        self.color_hue = current_filters.get('color_hue')
        self.color_range = current_filters.get('color_range') or 30
        self.heatmap_threshold = current_filters.get('heatmap_threshold', 75)
        if self.heatmap_threshold is None:
            self.heatmap_threshold = 75
        self.mask_filter_path = current_filters.get('mask_filter_path')

        self._connect_signals()
        self._configure_ranges()
        self._load_filters(current_filters)
        self._apply_dataset_capabilities()
        self._refresh_enabled_state()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _connect_signals(self):
        self.comment_filter_enabled.toggled.connect(self._refresh_enabled_state)
        self.color_filter_enabled.toggled.connect(self._refresh_enabled_state)
        self.mask_filter_enabled.toggled.connect(self._refresh_enabled_state)
        for check in (self.area_min_enabled, self.area_max_enabled,
                      self.temperature_min_enabled, self.temperature_max_enabled):
            check.toggled.connect(self._refresh_enabled_state)
        for radio in (self.heatmap_off_radio, self.heatmap_filter_radio, self.heatmap_display_radio):
            radio.toggled.connect(self._refresh_enabled_state)

        self.color_button.clicked.connect(self.select_color)
        self.range_slider.valueChanged.connect(self.on_range_changed)
        self.heatmap_threshold_slider.valueChanged.connect(self.on_heatmap_threshold_changed)
        self.view_heatmap_button.clicked.connect(self.open_heatmap_viewer)
        self.mask_browse_button.clicked.connect(self.browse_mask_image)
        self.mask_clear_button.clicked.connect(self.clear_mask_image)
        self.clear_button.clicked.connect(self.clear_all_filters)
        self.apply_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def _configure_ranges(self):
        for spin in (self.min_area_spin, self.max_area_spin):
            spin.setRange(0, MAX_AREA_PX)
            spin.setSuffix(self.tr(" px"))
            spin.setGroupSeparatorShown(True)

        low, high = TEMPERATURE_LIMITS[self.temperature_unit]
        suffix = " °F" if self.temperature_unit == 'F' else " °C"
        for spin in (self.min_temp_spin, self.max_temp_spin):
            spin.setDecimals(1)
            spin.setRange(low, high)
            spin.setSuffix(suffix)

    def _load_filters(self, filters):
        """Set every control from a filter dict."""
        self.flagged_filter_enabled.setChecked(bool(filters.get('flagged_only', False)))
        self.hide_duplicates_enabled.setChecked(bool(filters.get('hide_duplicates', False)))

        comment = filters.get('comment_filter')
        self.comment_filter_enabled.setChecked(bool(comment))
        self.comment_pattern_input.setText(comment or '')

        self.color_filter_enabled.setChecked(self.color_hue is not None)
        if filters.get('color_filter_mode') == 'exclude':
            self.color_exclude_radio.setChecked(True)
        else:
            self.color_include_radio.setChecked(True)
        self.range_slider.setValue(int(self.color_range))
        self.on_range_changed(self.range_slider.value())
        self.update_color_preview()

        area_min, area_max = filters.get('area_min'), filters.get('area_max')
        self.area_min_enabled.setChecked(area_min is not None)
        self.area_max_enabled.setChecked(area_max is not None)
        self.min_area_spin.setValue(int(area_min) if area_min is not None else DEFAULT_AREA_BOUNDS[0])
        self.max_area_spin.setValue(int(area_max) if area_max is not None else DEFAULT_AREA_BOUNDS[1])

        temp_min, temp_max = filters.get('temperature_min'), filters.get('temperature_max')
        default_low, default_high = DEFAULT_TEMPERATURE_BOUNDS[self.temperature_unit]
        self.temperature_min_enabled.setChecked(temp_min is not None)
        self.temperature_max_enabled.setChecked(temp_max is not None)
        self.min_temp_spin.setValue(self._from_celsius(temp_min) if temp_min is not None else default_low)
        self.max_temp_spin.setValue(self._from_celsius(temp_max) if temp_max is not None else default_high)

        mode = filters.get('heatmap_mode', 'off')
        if mode == 'filter':
            self.heatmap_filter_radio.setChecked(True)
        elif mode == 'display':
            self.heatmap_display_radio.setChecked(True)
        else:
            self.heatmap_off_radio.setChecked(True)
        self.heatmap_threshold_slider.setValue(int(self.heatmap_threshold))
        self.on_heatmap_threshold_changed(self.heatmap_threshold_slider.value())

        self.mask_filter_enabled.setChecked(self.mask_filter_path is not None)
        if filters.get('mask_filter_mode') == 'exclude':
            self.mask_exclude_radio.setChecked(True)
        else:
            self.mask_include_radio.setChecked(True)
        self._show_mask_path()

    def _apply_dataset_capabilities(self):
        """Offer only the filters this dataset can answer, and say why the rest are off."""
        # Thermal imagery has temperatures and no detection colour: the hue
        # of a palette entry is not something to filter on.
        self.color_unavailable_label.setVisible(self.is_thermal)
        if self.is_thermal:
            self.color_filter_enabled.setChecked(False)
        self.color_filter_enabled.setEnabled(not self.is_thermal)

        self.temperature_unavailable_label.setVisible(not self.is_thermal)
        if not self.is_thermal:
            self.temperature_min_enabled.setChecked(False)
            self.temperature_max_enabled.setChecked(False)
        self.temperature_min_enabled.setEnabled(self.is_thermal)
        self.temperature_max_enabled.setEnabled(self.is_thermal)

        self.heatmap_unavailable_label.setVisible(not self.heatmap_available)
        if not self.heatmap_available:
            self.heatmap_off_radio.setChecked(True)
        for radio in (self.heatmap_off_radio, self.heatmap_filter_radio, self.heatmap_display_radio):
            radio.setEnabled(self.heatmap_available)

        if self.missing_dimensions:
            self.dimensions_warning_label.setText(self.tr(
                "{count} image(s) with AOIs have no recorded dimensions and could not be read; "
                "their AOIs are not density- or mask-filtered.").format(count=self.missing_dimensions))
        self.dimensions_warning_label.setVisible(bool(self.missing_dimensions))

    def showEvent(self, event):
        """Override showEvent to ensure dialog receives focus on macOS."""
        super().showEvent(event)
        # On macOS, modal dialogs sometimes need explicit focus
        self.activateWindow()
        self.raise_()
        if self.comment_filter_enabled.isChecked():
            self.comment_pattern_input.setFocus()

    # ------------------------------------------------------------------
    # Control state
    # ------------------------------------------------------------------

    def _refresh_enabled_state(self, *_):
        """Enable each control only while the filter it belongs to is on."""
        self.comment_pattern_input.setEnabled(self.comment_filter_enabled.isChecked())

        color_on = self.color_filter_enabled.isChecked() and not self.is_thermal
        for control in (self.color_button, self.range_slider, self.color_include_radio, self.color_exclude_radio):
            control.setEnabled(color_on)

        self.min_area_spin.setEnabled(self.area_min_enabled.isChecked())
        self.max_area_spin.setEnabled(self.area_max_enabled.isChecked())
        self.min_temp_spin.setEnabled(self.temperature_min_enabled.isChecked())
        self.max_temp_spin.setEnabled(self.temperature_max_enabled.isChecked())

        heatmap_on = self.heatmap_mode() != 'off'
        self.heatmap_threshold_slider.setEnabled(heatmap_on and self.heatmap_available)
        self._update_heatmap_info_label()

        mask_on = self.mask_filter_enabled.isChecked()
        for control in (self.mask_include_radio, self.mask_exclude_radio, self.mask_browse_button,
                        self.mask_clear_button, self.mask_path_display):
            control.setEnabled(mask_on)

    def heatmap_mode(self):
        """'off', 'filter' or 'display', from the radio buttons."""
        if self.heatmap_filter_radio.isChecked():
            return 'filter'
        if self.heatmap_display_radio.isChecked():
            return 'display'
        return 'off'

    def select_color(self):
        """Open color picker dialog."""
        initial_color = QColor(Qt.white)
        if self.color_hue is not None:
            r, g, b = colorsys.hsv_to_rgb(self.color_hue / 360.0, 1.0, 1.0)
            initial_color = QColor(int(r * 255), int(g * 255), int(b * 255))

        color = QColorDialog.getColor(initial_color, self, self.tr("Select Target Hue"))

        if color.isValid():
            # Qt hue is 0-359, or -1 for an achromatic colour - which has no
            # hue to match; red (0) would be a guess the operator never made.
            h = color.getHsv()[0]
            if h == -1:
                QMessageBox.information(
                    self, self.tr("No Hue"),
                    self.tr("Grey, white and black have no hue. Pick a color to filter on."))
                return
            self.color_hue = h
            self.update_color_preview()

    def update_color_preview(self):
        """Update the color preview square and label."""
        if self.color_hue is not None:
            r, g, b = colorsys.hsv_to_rgb(self.color_hue / 360.0, 1.0, 1.0)
            self.color_preview.setStyleSheet(
                f"QLabel {{ background-color: rgb({int(r * 255)}, {int(g * 255)}, {int(b * 255)}); "
                f"border: 1px solid gray; }}")
            self.hue_label.setText(self.tr("Hue: {hue}°").format(hue=self.color_hue))
        else:
            self.color_preview.setStyleSheet("QLabel { background-color: white; border: 1px solid gray; }")
            self.hue_label.setText(self.tr("No color selected"))

    def on_range_changed(self, value):
        """Handle range slider changes."""
        self.color_range = value
        self.range_value_label.setText(f"{value}°")

    def on_heatmap_threshold_changed(self, value):
        """Handle heatmap threshold slider changes."""
        self.heatmap_threshold = value
        self.heatmap_threshold_label.setText(f"{value}%")
        self._update_heatmap_info_label()

    def _update_heatmap_info_label(self):
        """Say what the density filter will do at the current settings."""
        mode = self.heatmap_mode()
        if mode == 'filter':
            text = self.tr("AOIs at positions where detections repeat across images "
                           "(at or above the threshold) will be hidden")
        elif mode == 'display':
            text = self.tr("Only AOIs at positions where detections repeat across images "
                           "(at or above the threshold) will be shown")
        else:
            text = self.tr("Heatmap spatial filtering is disabled")
        if (mode != 'off' and self.heatmap_service is not None and self.heatmap_available
                and not self.heatmap_service.has_hot_zones(self.heatmap_threshold)):
            text += "\n" + self.tr("No position repeats often enough to be a hot zone at this threshold.")
        self.heatmap_info_label.setText(text)

    def browse_mask_image(self):
        """Open file dialog to select a mask image."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Select Mask Image"),
            "",
            self.tr("Images (*.png *.jpg *.jpeg *.bmp *.tiff);;All Files (*)")
        )

        if not file_path:
            return
        if not MaskFilterService.is_readable(file_path):
            QMessageBox.warning(
                self, self.tr("Invalid Image"),
                self.tr("Could not load the selected image. Please choose a valid image file."))
            return
        self.mask_filter_path = file_path
        self._show_mask_path()

    def clear_mask_image(self):
        """Clear the selected mask image."""
        self.mask_filter_path = None
        self._show_mask_path()

    def _show_mask_path(self):
        if self.mask_filter_path:
            self.mask_path_display.setText(os.path.basename(self.mask_filter_path))
            self.mask_path_display.setToolTip(self.mask_filter_path)
        else:
            self.mask_path_display.clear()
            self.mask_path_display.setToolTip('')

    def open_heatmap_viewer(self):
        """Open the heatmap viewer dialog."""
        if self.heatmap_service is None or not self.heatmap_service.has_data():
            QMessageBox.information(
                self, self.tr("Heatmap"),
                self.tr("No heatmap data available. Image dimensions could not be determined."))
            return

        from core.views.images.viewer.dialogs.HeatmapViewerDialog import HeatmapViewerDialog
        viewer = HeatmapViewerDialog(
            self, self.heatmap_service,
            currentThreshold=self.heatmap_threshold,
            currentGridSize=self.heatmap_service.get_stats()['gridSize']
        )
        if viewer.exec():
            # Sync threshold back from viewer
            self.heatmap_threshold_slider.setValue(viewer.get_threshold())
            self.on_heatmap_threshold_changed(self.heatmap_threshold_slider.value())

    def clear_all_filters(self):
        """Clear all filter settings."""
        self.color_hue = None
        self.mask_filter_path = None
        self.heatmap_threshold = 75
        self._load_filters({})
        self._apply_dataset_capabilities()
        self._refresh_enabled_state()

    # ------------------------------------------------------------------
    # Result
    # ------------------------------------------------------------------

    def validation_error(self):
        """Why the settings cannot be applied as they stand, or None.

        A filter that is ticked but incomplete used to be dropped silently on
        Apply, so the operator believed it was filtering.
        """
        if self.comment_filter_enabled.isChecked() and not self.comment_pattern_input.text().strip():
            return self.tr("Enter a comment pattern, or turn the comment filter off.")
        if self.color_filter_enabled.isChecked() and not self.is_thermal and self.color_hue is None:
            return self.tr("Select a target color, or turn the color filter off.")
        if (self.area_min_enabled.isChecked() and self.area_max_enabled.isChecked()
                and self.min_area_spin.value() > self.max_area_spin.value()):
            return self.tr("The minimum pixel area is larger than the maximum.")
        if (self.temperature_min_enabled.isChecked() and self.temperature_max_enabled.isChecked()
                and self.min_temp_spin.value() > self.max_temp_spin.value()):
            return self.tr("The minimum temperature is higher than the maximum.")
        if self.mask_filter_enabled.isChecked():
            if not self.mask_filter_path:
                return self.tr("Choose a mask image, or turn the mask filter off.")
            if not MaskFilterService.is_readable(self.mask_filter_path):
                return self.tr("The mask image could not be read:\n{path}").format(path=self.mask_filter_path)
        return None

    def accept(self):
        """Apply only settings that will do what they say."""
        error = self.validation_error()
        if error:
            QMessageBox.warning(self, self.tr("Check Filters"), error)
            return
        super().accept()

    def _from_celsius(self, value):
        return value * 1.8 + 32.0 if self.temperature_unit == 'F' else value

    def _to_celsius(self, value):
        return (value - 32.0) / 1.8 if self.temperature_unit == 'F' else value

    def get_filters(self):
        """Get the current filter settings.

        Returns:
            dict: Filter settings {
                'flagged_only': bool,
                'hide_duplicates': bool,
                'comment_filter': str or None,
                'color_hue': int or None,
                'color_range': int or None,
                'color_filter_mode': 'include' or 'exclude',
                'area_min': float or None (None = no lower bound),
                'area_max': float or None (None = no upper bound),
                'temperature_min': float or None (in Celsius),
                'temperature_max': float or None (in Celsius),
                'heatmap_mode': str ('off', 'filter', or 'display'),
                'heatmap_threshold': int (0-100, % of peak density),
                'mask_filter_path': str or None,
                'mask_filter_mode': 'include' or 'exclude'
            }
        """
        comment_pattern = None
        if self.comment_filter_enabled.isChecked():
            comment_pattern = self.comment_pattern_input.text().strip() or None

        color_on = self.color_filter_enabled.isChecked() and not self.is_thermal and self.color_hue is not None

        temp_min = temp_max = None
        if self.is_thermal:
            if self.temperature_min_enabled.isChecked():
                temp_min = self._to_celsius(self.min_temp_spin.value())
            if self.temperature_max_enabled.isChecked():
                temp_max = self._to_celsius(self.max_temp_spin.value())

        return {
            'flagged_only': self.flagged_filter_enabled.isChecked(),
            'hide_duplicates': self.hide_duplicates_enabled.isChecked(),
            'comment_filter': comment_pattern,
            'color_hue': self.color_hue if color_on else None,
            'color_range': self.color_range if color_on else None,
            'color_filter_mode': 'exclude' if self.color_exclude_radio.isChecked() else 'include',
            'area_min': float(self.min_area_spin.value()) if self.area_min_enabled.isChecked() else None,
            'area_max': float(self.max_area_spin.value()) if self.area_max_enabled.isChecked() else None,
            'temperature_min': temp_min,
            'temperature_max': temp_max,
            'heatmap_mode': self.heatmap_mode() if self.heatmap_available else 'off',
            'heatmap_threshold': self.heatmap_threshold,
            'mask_filter_path': self.mask_filter_path if self.mask_filter_enabled.isChecked() else None,
            'mask_filter_mode': 'exclude' if self.mask_exclude_radio.isChecked() else 'include'
        }
