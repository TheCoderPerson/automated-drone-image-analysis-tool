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
from algorithms.images.HSVColorRange.services.HSVColorRangeOptions import HSVOptionsError, parse_hsv_configs
from algorithms.images.HSVColorRange.views.HSVColorRangeWizard_ui import Ui_HSVColorRangeWizard
from algorithms.images.HSVColorRange.views.HSVColorRowWizardWidget import HSVColorRowWizardWidget
from algorithms.Shared.views.HSVColorRangeRangeViewer import HSVColorRangeRangeViewer
from algorithms.Shared.views.ColorSelectionMenu import ColorSelectionMenu
from core.services.LoggerService import LoggerService
from helpers.IconHelper import IconHelper
from helpers.TranslationMixin import TranslationMixin
from helpers.ColorUtils import ColorUtils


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
            "When enabled, the viewer also highlights the pixels around each AOI whose hue\n"
            "is within +/- {0} (OpenCV units) of the mean hue of the AOI's detected pixels.\n"
            "Pixels with saturation below {1}% or value below {2}% are excluded.\n"
            "Display only: AOI count, size, position and confidence are unchanged."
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
        # Extract the center HSV color from the data
        # The dialog returns 'center_hsv' or we can use 'h', 's', 'v' directly
        if 'center_hsv' in hsv_data:
            h, s, v = hsv_data['center_hsv']
        elif 'h' in hsv_data and 's' in hsv_data and 'v' in hsv_data:
            # Convert from 0-1 range to OpenCV range (0-179, 0-255, 0-255)
            h = ColorUtils.hue_fraction_to_opencv(hsv_data['h']) % 180
            s = int(hsv_data['s'] * 255)
            v = int(hsv_data['v'] * 255)
        else:
            return  # Invalid data

        # Convert HSV to RGB (OpenCV format: H=0-179, S=0-255, V=0-255)
        # If we have fractional values, use them directly
        if 'h' in hsv_data and isinstance(hsv_data['h'], float) and 0 <= hsv_data['h'] <= 1:
            # Already in 0-1 range, convert to OpenCV for RGB conversion
            h_cv = ColorUtils.hue_fraction_to_opencv(hsv_data['h']) % 180
            s_cv = int(hsv_data['s'] * 255)
            v_cv = int(hsv_data['v'] * 255)
        else:
            # Already in OpenCV range
            h_cv, s_cv, v_cv = h, s, v

        hsv_array = np.uint8([[[h_cv, s_cv, v_cv]]])
        bgr = cv2.cvtColor(hsv_array, cv2.COLOR_HSV2BGR)[0][0]
        b, g, r = int(bgr[0]), int(bgr[1]), int(bgr[2])
        color = QColor(r, g, b)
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
        row = HSVColorRowWizardWidget(self.colorsContainer, color, tolerance_index, from_hsv_picker=from_hsv_picker,
                                      ignore_hue_when_achromatic=True)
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

        # The ranges exactly as the service will run them (see get_options)
        hsv_ranges_list = [{'rgb': row.get_rgb(), 'hsv_ranges': self._row_hsv_ranges(row),
                            'ignore_hue_when_achromatic': True}
                           for row in self.color_rows]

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
        hsv_configs = [{'selected_color': row.get_rgb(), 'hsv_ranges': self._row_hsv_ranges(row)}
                       for row in self.color_rows]
        options['hsv_configs'] = hsv_configs

        # Legacy format: derive thresholds from first row
        options['selected_color'] = hsv_configs[0]['selected_color']
        options['hsv_ranges'] = dict(hsv_configs[0]['hsv_ranges'])
        first = options['hsv_ranges']
        # Mean half-width in OpenCV units, which is how the oldest format read them
        options['hue_threshold'] = int(round((first['h_minus'] + first['h_plus']) * 90))
        options['saturation_threshold'] = int(round((first['s_minus'] + first['s_plus']) * 127.5))
        options['value_threshold'] = int(round((first['v_minus'] + first['v_plus']) * 127.5))
        self._apply_expansion_options(options)
        return options

    @staticmethod
    def _row_hsv_ranges(row):
        """A row's centre and offsets as fractions, the nine keys the service reads.

        Tolerance-preset rows derive them from the colour, picker rows carry
        their own; either way a grey's undefined hue (-1) is stored as 0.
        """
        ranges = row.get_hsv_ranges_fractional()
        out = {k: float(ranges[k]) for k in ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')}
        out['h'] = max(0.0, out['h']) % 1.0
        return out

    @classmethod
    def _tolerance_index_for(cls, rgb, hsv_ranges):
        """The tolerance preset a saved colour was configured with, or None.

        A colour saved from a preset row is centred on its own colour with
        symmetric offsets equal to the preset. Anything else - picker ranges,
        or a colour saved by the advanced controller - is shown with its exact
        ranges instead.
        """
        h, s, v, _ = QColor(*rgb).getHsvF()
        centre = (max(0.0, h) % 1.0, s, v)
        stored = (hsv_ranges['h'], hsv_ranges['s'], hsv_ranges['v'])
        if any(abs(a - b) > 1e-6 for a, b in zip(centre, stored)):
            return None
        tolerance = (ColorUtils.hue_fraction_to_opencv(hsv_ranges['h_minus']),
                     int(round(hsv_ranges['s_minus'] * 255)), int(round(hsv_ranges['v_minus'] * 255)))
        symmetric = (ColorUtils.hue_fraction_to_opencv(hsv_ranges['h_plus']) == tolerance[0]
                     and int(round(hsv_ranges['s_plus'] * 255)) == tolerance[1]
                     and int(round(hsv_ranges['v_plus'] * 255)) == tolerance[2])
        if not symmetric:
            return None
        for index, (_, values) in enumerate(HSVColorRowWizardWidget.TOLERANCE_PRESETS):
            if tuple(values) == tolerance:
                return index
        return None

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

        # What get_options writes - and every older format - is read the way
        # the service runs it. Reading only 'color_ranges', which get_options
        # never wrote, reloaded a multi-colour setup as its first colour alone.
        try:
            configs = parse_hsv_configs(options)
        except HSVOptionsError as e:
            self.logger.error(f"HSV Color Range wizard: could not load saved colours: {e}")
            configs = []

        legacy_preset = (options.get('tolerance_index') not in (None, '')
                         and not any(options.get(k) for k in ('hsv_configs', 'hsv_ranges', 'hsv_window')))
        if configs and legacy_preset:
            # Single colour saved by an early wizard as colour + preset index
            try:
                index = int(options['tolerance_index'])
            except (TypeError, ValueError):
                index = 2
            self.add_color_row(QColor(*configs[0]['selected_color']), index)
        elif configs:
            for config in configs:
                rgb, hsv_ranges = config['selected_color'], config['hsv_ranges']
                index = self._tolerance_index_for(rgb, hsv_ranges)
                if index is None:
                    self.add_color_row(QColor(*rgb), from_hsv_picker=True, hsv_ranges=hsv_ranges)
                else:
                    self.add_color_row(QColor(*rgb), index)
        elif options.get('color_ranges'):
            # Colour-and-preset list kept readable for older wizard settings
            color_ranges = options['color_ranges']
            if isinstance(color_ranges, str):
                color_ranges = literal_eval(color_ranges)
            for color_config in color_ranges:
                if isinstance(color_config, dict):
                    selected_color = color_config.get('selected_color')
                    tolerance_index = color_config.get('tolerance_index', 2)  # Default to Moderate
                    if isinstance(selected_color, str):
                        selected_color = literal_eval(selected_color)
                    if selected_color:
                        self.add_color_row(QColor(selected_color[0], selected_color[1], selected_color[2]),
                                           int(tolerance_index))

        if hasattr(self, 'hueExpansionCheck') and 'hue_expansion' in options:
            try:
                self.hueExpansionCheck.setChecked(int(options.get('hue_expansion') or 0) > 0)
            except (TypeError, ValueError):
                self.hueExpansionCheck.setChecked(False)

        self._update_empty_state()
        self._update_view_range_button()
        # Note: validation_changed is already emitted by add_color_row/remove_color_row
