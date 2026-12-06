"""
Wizard controller for Color Range (HSV) algorithm.

Provides a simplified, guided interface for configuring HSV color range detection.
"""

from PySide6.QtWidgets import QWidget, QLabel, QSizePolicy, QPushButton, QHBoxLayout, QVBoxLayout, QCheckBox

from algorithms import DetectionExpansion as _DE
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt, Signal
import cv2
import numpy as np
from ast import literal_eval

from algorithms.AlgorithmController import AlgorithmController
from algorithms.images.HSVColorRange.views.HSVColorRangeWizard_ui import Ui_HSVColorRangeWizard
from algorithms.images.HSVColorRange.views.HSVColorRowWizardWidget import HSVColorRowWizardWidget
from algorithms.images.HSVColorRange.controllers.HSVColorRangeViewerController import HSVColorRangeRangeViewer
from algorithms.Shared.views.ColorSelectionMenu import ColorSelectionMenu
from core.services.LoggerService import LoggerService
from helpers.ColorUtils import ColorUtils
from helpers.IconHelper import IconHelper
from helpers.TranslationMixin import TranslationMixin


class HSVColorRangeWizardController(TranslationMixin, QWidget, Ui_HSVColorRangeWizard, AlgorithmController):
    """Wizard controller for Color Range (HSV) algorithm."""

    # Signal emitted when validation state changes (e.g., when rows are added/removed)
    validation_changed = Signal()

    def __init__(self, config, theme):
        """Initialize the wizard controller."""
        QWidget.__init__(self)
        AlgorithmController.__init__(self, config)
        self.theme = theme
        self.logger = LoggerService()

        # List of color row widgets
        self.color_rows = []

        self.setupUi(self)
        self._wire_up_ui()

    def _wire_up_ui(self):
        """Attach custom widgets and set defaults."""
        # Update container layout spacing and margins to 0 for table appearance
        self.colorsLayout.setSpacing(0)
        self.colorsLayout.setContentsMargins(0, 0, 0, 0)

        # Empty state label
        self.emptyLabel = QLabel(
            self.tr("No Colors Selected"),
            self.colorsContainer
        )
        self.emptyLabel.setAlignment(Qt.AlignCenter)
        self.emptyLabel.setStyleSheet("color: #888; font-style: italic;")
        self.emptyLabel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.colorsLayout.addWidget(self.emptyLabel, 1, Qt.AlignCenter)

        # View Range button (hidden until colors are added)
        self.viewRangeButton = QPushButton(
            self.tr("View Range"),
            self.widgetAddButton
        )
        self.viewRangeButton.setFont(self.addColorButton.font())
        self.viewRangeButton.setIcon(IconHelper.create_icon('fa6s.eye', self.theme))
        self.viewRangeButton.clicked.connect(self.view_range_button_clicked)
        self.viewRangeButton.hide()
        # Insert before the spacer
        self.horizontalLayout_add.insertWidget(1, self.viewRangeButton)

        # Common color selection menu (HSV mode with HSV picker)
        self.color_selection_menu = ColorSelectionMenu(
            self,
            on_color_selected=self._on_color_selected_from_menu,
            get_default_qcolor=self._get_default_qcolor,
            on_hsv_selected=self._on_hsv_selected_from_picker,
            on_recent_color_selected=self._on_recent_color_selected,
            mode='HSV'
        )
        self.color_selection_menu.attach_to(self.addColorButton)

        self._build_expansion_controls()

        # Update empty state visibility
        self._update_empty_state()
        self._update_view_range_button()
        self.validation_changed.emit()

    def _build_expansion_controls(self):
        """Append optional hue expansion checkbox. Defaults are fixed in DetectionExpansion."""
        container = QWidget(self)
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(4)

        row = QHBoxLayout()
        self.hueExpansionCheck = QCheckBox(self.tr("Hue Expansion"), container)
        self.hueExpansionCheck.setToolTip(self.tr(
            "When enabled, expand each AOI through neighbors whose hue is within +/- {0}\n"
            "(OpenCV units) of the mean hue of the original detected pixels.\n"
            "Pixels with saturation below {1}% or value below {2}% are excluded."
        ).format(
            _DE.DEFAULT_HUE_EXPANSION,
            _DE.DEFAULT_HUE_EXPANSION_SAT_FLOOR_PCT,
            _DE.DEFAULT_HUE_EXPANSION_VAL_FLOOR_PCT,
        ))
        row.addWidget(self.hueExpansionCheck)
        row.addStretch(1)
        v.addLayout(row)

        # Insert above the trailing vertical spacer in the root layout.
        self.verticalLayout_root.insertWidget(self.verticalLayout_root.count() - 1, container)

        # Ensure an in-page widget has focus so the dialog Close button doesn't take it
        try:
            self.addColorButton.setFocus(Qt.OtherFocusReason)
        except Exception:
            pass

    def _get_default_qcolor(self):
        """Return the most recent color or a sensible default."""
        if self.color_rows:
            return self.color_rows[-1].get_color()
        return QColor(255, 0, 0)

    def _on_color_selected_from_menu(self, color: QColor):
        """Handle color chosen from the shared color selection menu."""
        self.add_color_row(color)

    def _on_hsv_selected_from_picker(self, hsv_data: dict):
        """Handle HSV color range selected from HSV picker dialog."""
        if all(key in hsv_data for key in ('h', 's', 'v')):
            # Fractional (0-1) centre colour: the form every settings screen stores
            h, s, v = (min(1.0, max(0.0, float(hsv_data[key]))) for key in ('h', 's', 'v'))
            color = QColor.fromHsvF(h, s, v)
        elif 'center_hsv' in hsv_data:
            # Centre colour in OpenCV units (H 0-179, S/V 0-255)
            h_cv, s_cv, v_cv = (int(value) for value in hsv_data['center_hsv'])
            hsv_array = np.uint8([[[h_cv % ColorUtils.HUE_UNITS, s_cv, v_cv]]])
            bgr = cv2.cvtColor(hsv_array, cv2.COLOR_HSV2BGR)[0][0]
            color = QColor(int(bgr[2]), int(bgr[1]), int(bgr[0]))
        else:
            return  # Invalid data

        # Pass the full hsv_data dict so ranges can be displayed
        self.add_color_row(color, from_hsv_picker=True, hsv_ranges=hsv_data)

    def _on_recent_color_selected(self, color_data: dict):
        """Handle a color chosen from the recent colors list.

        Recent HSV entries are shaped ``{'selected_color': (r, g, b), 'hsv_ranges': {...}}``
        where ``hsv_ranges`` holds fractional (0-1) center/range values. When ranges are
        present the row is shown in HSV-picker mode with those exact ranges; otherwise it
        falls back to the default tolerance preset (mirrors the non-wizard controller).
        """
        try:
            selected_color = color_data.get('selected_color', (255, 0, 0))
            r, g, b = selected_color
            color = QColor(r, g, b)
            hsv_ranges = color_data.get('hsv_ranges')
            if hsv_ranges:
                self.add_color_row(color, from_hsv_picker=True, hsv_ranges=hsv_ranges)
            else:
                self.add_color_row(color)
        except Exception as e:
            self.logger.error(f"Error handling recent color selection: {e}")

    def add_color_row(self, color, tolerance_index=2, from_hsv_picker=False, hsv_ranges=None):
        """
        Add a new color row widget.

        Args:
            color: QColor or tuple (r, g, b) for the target color
            tolerance_index: Tolerance preset index (0-4, default 2 = Moderate)
            from_hsv_picker: If True, color was added via HSV picker (show ranges instead of tolerance dropdown)
            hsv_ranges: Optional dict with HSV ranges (h, s, v, h_minus, h_plus, etc.) when from_hsv_picker is True
        """
        row = HSVColorRowWizardWidget(self.colorsContainer, color, tolerance_index, from_hsv_picker=from_hsv_picker)
        row.delete_requested.connect(self.remove_color_row)
        row.changed.connect(self._on_color_changed)

        # Set HSV ranges if provided (after connecting signals so display updates properly)
        if from_hsv_picker and hsv_ranges:
            row.hsv_ranges = hsv_ranges
            # Force update the display and visibility
            row._apply_mode_visibility()

        self.color_rows.append(row)
        self.colorsLayout.addWidget(row, 0, Qt.AlignTop)

        # Clear focus from Add Color button
        self.addColorButton.clearFocus()

        # Update border styles for all rows to maintain table appearance
        self._update_row_borders()

        self._update_empty_state()
        self._update_view_range_button()
        self.validation_changed.emit()

    def remove_color_row(self, row):
        """
        Remove a color row widget.

        Args:
            row: HSVColorRowWidget instance to remove
        """
        if row in self.color_rows:
            self.color_rows.remove(row)
            self.colorsLayout.removeWidget(row)
            row.deleteLater()

            # Update border styles for all rows to maintain table appearance
            self._update_row_borders()

            self._update_empty_state()
            self._update_view_range_button()

    def _update_row_borders(self):
        """Update border styles for all rows to create table appearance."""
        for row in self.color_rows:
            if hasattr(row, '_update_border_style'):
                row._update_border_style()

    def _on_color_changed(self):
        """Handle when any color row changes."""
        pass  # Could add validation or other updates here

    def _update_empty_state(self):
        """Show a centered message when no colors are configured."""
        if self.color_rows:
            self.emptyLabel.hide()
        else:
            self.emptyLabel.show()

    def _update_view_range_button(self):
        """Show/hide view range button based on whether colors are configured."""
        if self.color_rows:
            self.viewRangeButton.show()
        else:
            self.viewRangeButton.hide()

    def view_range_button_clicked(self):
        """
        Handles the view range button click.

        Opens the View Range dialog, displaying detection regions for all
        configured HSV colors. For multiple colors, the viewer combines them (OR).
        """
        if not self.color_rows:
            return

        # Build HSV ranges list for viewer (multi-color mode). Each row's
        # fractional ranges are passed through unchanged so the viewer builds
        # its mask with the same helper as the detection service.
        hsv_ranges_list = [
            {'rgb': row.get_rgb(), 'hsv_ranges': self._row_hsv_ranges(row)}
            for row in self.color_rows
        ]

        # Pass all colors to viewer using multi-color mode
        if hsv_ranges_list:
            rangeDialog = HSVColorRangeRangeViewer(hsv_ranges_list=hsv_ranges_list)
            rangeDialog.exec()

    def get_options(self):
        """Get algorithm options mapped to service-expected keys (like non-wizard)."""
        options = dict()

        if not self.color_rows:
            # Expected by services
            options['hsv_configs'] = []
            options['hsv_ranges'] = None
            options['selected_color'] = None
            options['hue_threshold'] = None
            options['saturation_threshold'] = None
            options['value_threshold'] = None
            self._apply_expansion_options(options)
            return options

        # New format: list of HSV configurations (matches non-wizard controller)
        hsv_configs = []
        for row in self.color_rows:
            hsv_config = {
                'selected_color': row.get_rgb(),
                'hsv_ranges': self._row_hsv_ranges(row)
            }
            if not row.has_hsv_ranges():
                # Remember which preset the row uses so load_options can restore it
                hsv_config['tolerance_index'] = row.get_tolerance_index()
            hsv_configs.append(hsv_config)
        options['hsv_configs'] = hsv_configs

        # Legacy format: derive thresholds from first row
        first_ranges = hsv_configs[0]['hsv_ranges']
        options['selected_color'] = hsv_configs[0]['selected_color']
        options['hsv_ranges'] = dict(first_ranges)
        options['hue_threshold'] = ColorUtils.hue_width_fraction_to_cv(
            (first_ranges['h_minus'] + first_ranges['h_plus']) / 2)
        options['saturation_threshold'] = ColorUtils.unit_fraction_to_u8(
            (first_ranges['s_minus'] + first_ranges['s_plus']) / 2)
        options['value_threshold'] = ColorUtils.unit_fraction_to_u8(
            (first_ranges['v_minus'] + first_ranges['v_plus']) / 2)
        self._apply_expansion_options(options)
        return options

    @staticmethod
    def _row_hsv_ranges(row):
        """Return a row's centre colour and widths as a plain fractional dict."""
        ranges = row.get_hsv_ranges_fractional()
        return {key: ranges.get(key) for key in
                ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')}

    def _apply_expansion_options(self, options):
        """Populate hue-expansion option keys based on the checkbox state."""
        if hasattr(self, 'hueExpansionCheck') and self.hueExpansionCheck.isChecked():
            options['hue_expansion'] = _DE.DEFAULT_HUE_EXPANSION
            options['hue_expansion_sat_floor'] = _DE.DEFAULT_HUE_EXPANSION_SAT_FLOOR_PCT
            options['hue_expansion_val_floor'] = _DE.DEFAULT_HUE_EXPANSION_VAL_FLOOR_PCT
        else:
            options['hue_expansion'] = 0
            options['hue_expansion_sat_floor'] = 0
            options['hue_expansion_val_floor'] = 0

    @staticmethod
    def _literal(value):
        """Return a setting that may have been saved as a Python literal string."""
        if isinstance(value, str):
            try:
                return literal_eval(value)
            except (ValueError, SyntaxError):
                return None
        return value

    def _add_row_from_config(self, selected_color, hsv_ranges, tolerance_index=None):
        """Add the row for one saved colour entry.

        A saved preset index gives a preset row. Without one, ranges that match
        a preset also give a preset row, and any other ranges are shown as
        custom ranges. An entry with neither uses the default preset.
        """
        has_ranges = isinstance(hsv_ranges, dict) and all(key in hsv_ranges for key in ('h', 's', 'v'))
        try:
            if selected_color:
                color = QColor(int(selected_color[0]), int(selected_color[1]), int(selected_color[2]))
            elif has_ranges:
                h, s, v = (min(1.0, max(0.0, float(hsv_ranges[key]))) for key in ('h', 's', 'v'))
                color = QColor.fromHsvF(h, s, v)
            else:
                return
        except (TypeError, ValueError, IndexError) as e:
            self.logger.error(f"Skipping unreadable HSV color setting {selected_color!r}: {e}")
            return

        if not isinstance(tolerance_index, int) or isinstance(tolerance_index, bool):
            tolerance_index = HSVColorRowWizardWidget.tolerance_index_for_ranges(hsv_ranges) if has_ranges else 2
        if tolerance_index is None:
            self.add_color_row(color, from_hsv_picker=True, hsv_ranges=hsv_ranges)
        else:
            self.add_color_row(color, tolerance_index)

    def validate(self):
        """Validate configuration."""
        if not self.color_rows:
            return self.tr("Please add at least one color to detect.")
        return None

    def load_options(self, options):
        """Load options into UI."""
        if not isinstance(options, dict):
            return

        # Clear existing color rows
        for row in self.color_rows[:]:
            self.remove_color_row(row)

        # Current format: the list this controller (and the non-wizard one) writes
        hsv_configs = self._literal(options.get('hsv_configs'))
        if hsv_configs:
            for hsv_config in hsv_configs:
                if isinstance(hsv_config, dict):
                    self._add_row_from_config(
                        self._literal(hsv_config.get('selected_color')),
                        self._literal(hsv_config.get('hsv_ranges')),
                        hsv_config.get('tolerance_index'))

        # Older list format
        elif options.get('color_ranges'):
            for color_config in self._literal(options['color_ranges']):
                if isinstance(color_config, dict):
                    self._add_row_from_config(
                        self._literal(color_config.get('selected_color')),
                        self._literal(color_config.get('hsv_ranges')),
                        color_config.get('tolerance_index', 2))  # Default to Moderate

        # Fall back to legacy single-color formats
        elif options.get('selected_color') or options.get('hsv_ranges'):
            self._add_row_from_config(
                self._literal(options.get('selected_color')),
                self._literal(options.get('hsv_ranges')),
                options.get('tolerance_index'))

        if hasattr(self, 'hueExpansionCheck') and 'hue_expansion' in options:
            try:
                self.hueExpansionCheck.setChecked(int(options.get('hue_expansion') or 0) > 0)
            except (TypeError, ValueError):
                self.hueExpansionCheck.setChecked(False)

        self._update_empty_state()
        self._update_view_range_button()
        # Note: validation_changed is already emitted by add_color_row/remove_color_row
