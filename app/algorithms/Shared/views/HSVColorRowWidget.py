"""
HSV Color Row Widget

A widget representing a single HSV color range configuration row with:
- Color swatch (showing HSV values)
- HSV range controls (Hue, Saturation, Value min/max)
- Gradient display (min, mid, max)
- Delete button
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIntValidator, QPainter, QFont, QFontMetrics
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QFrame, QLabel,
                               QLineEdit, QPushButton, QSizePolicy, QColorDialog)
import qtawesome as qta
from algorithms.Shared.views.ColorGradientWidget import ColorGradientWidget
from core.services.color.CustomColorsService import get_custom_colors_service
from algorithms.Shared.views.ColorRangeDialog import ColorRangeDialog
from helpers.ColorUtils import ColorUtils
from helpers.TranslationMixin import TranslationMixin

RANGE_KEYS = ('h', 's', 'v', 'h_minus', 'h_plus', 's_minus', 's_plus', 'v_minus', 'v_plus')


def _hue_fraction(h):
    """A hue as a fraction of 360 degrees in 0-1; QColor's "no hue" (-1) is 0."""
    return max(0.0, float(h)) % 1.0


class ClickableColorSwatch(TranslationMixin, QFrame):
    """A clickable color swatch that opens HSV color picker when clicked and displays HSV values."""

    colorChanged = Signal(QColor)

    def __init__(self, parent=None, color=None, on_click_callback=None):
        super().__init__(parent)
        self._color = color or QColor(255, 0, 0)
        self._on_click_callback = on_click_callback
        self._hsv_values = None  # Store HSV values for display
        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)
        # Increase size to prevent text cutoff
        self.setMinimumSize(90, 40)
        self.setMaximumSize(90, 40)
        self.setCursor(Qt.PointingHandCursor)
        # Always initialize HSV values
        self._update_hsv_values()
        self._update_style()

    def setColor(self, color):
        """Set the color and update display."""
        self._color = color
        self._update_hsv_values()
        self._update_style()
        self.colorChanged.emit(color)

    def setHSV(self, h, s, v):
        """Set HSV values for display."""
        self._hsv_values = (h, s, v)
        self._update_style()

    def getColor(self):
        """Get the current color."""
        return self._color

    def _update_hsv_values(self):
        """Update HSV values from current color."""
        h, s, v, _ = self._color.getHsvF()
        # Convert to display format: H in degrees (0-359), S/V in percent (0-100).
        # Greys have no hue (-1), shown as 0 rather than -360.
        h_deg = int(round(_hue_fraction(h) * 360)) % 360
        s_pct = int(round(s * 100))
        v_pct = int(round(v * 100))
        self._hsv_values = (h_deg, s_pct, v_pct)

    def _update_style(self):
        """Update the stylesheet with current color."""
        r, g, b = self._color.red(), self._color.green(), self._color.blue()
        self.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); "
            f"border: 1px solid #888;"
        )
        if self._hsv_values:
            h, s, v = self._hsv_values
            self.setToolTip(
                self.tr(
                    "HSV: ({h}°, {s}%, {v}%)\nRGB: ({r}, {g}, {b})\nClick to change color"
                ).format(h=h, s=s, v=v, r=r, g=g, b=b)
            )
        else:
            self.setToolTip(
                self.tr("RGB: ({r}, {g}, {b})\nClick to change color").format(
                    r=r, g=g, b=b
                )
            )
        # Trigger repaint to show HSV text
        self.update()

    def paintEvent(self, event):
        """Override paint event to draw HSV text on the swatch."""
        super().paintEvent(event)
        # Always show HSV values if color is valid
        if self._color and self._color.isValid():
            # Ensure HSV values are set
            if not self._hsv_values:
                self._update_hsv_values()

            if self._hsv_values:
                h, s, v = self._hsv_values
                r, g, b = self._color.red(), self._color.green(), self._color.blue()
                text_color = Qt.white if (r + g + b) < 384 else Qt.black

                painter = QPainter(self)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(text_color)

                # Use smaller font that fits - remove parentheses to save space
                font = QFont(self.font())
                font.setPointSize(7)
                font.setBold(True)
                painter.setFont(font)

                # Draw HSV text centered - format without parentheses to prevent cutoff
                text = f"{h}°,{s}%,{v}%"

                # Check if text fits, if not use smaller font
                metrics = QFontMetrics(font)
                text_width = metrics.horizontalAdvance(text)
                if text_width > self.width() - 4:
                    font.setPointSize(6)
                    painter.setFont(font)

                painter.drawText(self.rect(), Qt.AlignCenter, text)
                painter.end()

    def mousePressEvent(self, event):
        """Handle mouse click to open color picker."""
        if event.button() == Qt.LeftButton:
            try:
                # Use custom callback if provided (for HSV picker), otherwise use RGB picker
                if self._on_click_callback:
                    self._on_click_callback()
                else:
                    custom_colors_service = get_custom_colors_service()
                    color = QColorDialog.getColor(self._color)
                    custom_colors_service.sync_with_dialog()
                    if color.isValid():
                        self.setColor(color)
            except Exception:
                pass
        super().mousePressEvent(event)


class HSVColorRowWidget(TranslationMixin, QWidget):
    """Widget representing a single HSV color range configuration."""
    # 2.6 exception: instantiated N times at runtime - the controller
    # builds one of these per colour the operator adds, which is not
    # something a .ui can describe.

    # Signal emitted when this row should be deleted
    delete_requested = Signal(QWidget)
    # Signal emitted when color or ranges change
    changed = Signal()

    def __init__(self, parent=None, color=None, h_minus=None, h_plus=None,
                 s_minus=None, s_plus=None, v_minus=None, v_plus=None,
                 hsv_ranges=None, ignore_hue_when_achromatic=False):
        """
        Initialize an HSV color row widget.

        Args:
            parent: Parent widget
            color: QColor or tuple (r, g, b) for the target color
            h_minus, h_plus: Hue range in OpenCV units (0-179)
            s_minus, s_plus: Saturation range (0-100%)
            v_minus, v_plus: Value range (0-100%)
                Offsets not given default to ColorUtils.DEFAULT_HSV_TOLERANCE.
            hsv_ranges: Dict with HSV range data (alternative to individual params).
                Its 'h', 's', 'v', when present, are the centre.
            ignore_hue_when_achromatic: Set when the algorithm matches a white,
                grey or black colour on every hue (see
                ColorUtils.hsv_ranges_to_bounds); the hue fields then show that
                instead of a window that is not used.
        """
        super().__init__(parent)
        self._ignore_hue_when_achromatic = ignore_hue_when_achromatic

        # Store color
        if color is None:
            self.color = QColor(255, 0, 0)  # Default to red
        elif isinstance(color, tuple):
            self.color = QColor(color[0], color[1], color[2])
        else:
            self.color = color

        # Initialize HSV window data (fractions: hue of 360 degrees, S/V of full scale)
        defaults = ColorUtils.default_hsv_offsets()
        if hsv_ranges:
            if all(hsv_ranges.get(k) is not None for k in ('h', 's', 'v')):
                # The stored centre is the source of truth. The colour is its
                # 8-bit RGB rendering: converting that back shifts the centre
                # and loses the hue of a grey altogether.
                h, s, v = (float(hsv_ranges[k]) for k in ('h', 's', 'v'))
            else:
                h, s, v, _ = self.color.getHsvF()
            self._hsv_window = {'h': _hue_fraction(h), 's': s, 'v': v}
            for key, default in defaults.items():
                value = hsv_ranges.get(key)
                self._hsv_window[key] = default if value is None else float(value)
        else:
            h, s, v, _ = self.color.getHsvF()
            given = {'h_minus': (h_minus, 180), 'h_plus': (h_plus, 180),
                     's_minus': (s_minus, 100), 's_plus': (s_plus, 100),
                     'v_minus': (v_minus, 100), 'v_plus': (v_plus, 100)}
            self._hsv_window = {'h': _hue_fraction(h), 's': s, 'v': v}
            for key, (value, scale) in given.items():
                self._hsv_window[key] = defaults[key] if value is None else value / scale

        self._setup_ui()
        self._update_inputs()
        self._apply_translations()
        self._update_display()

    def _setup_ui(self):
        """Set up the UI layout and widgets."""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)
        self.setFixedHeight(42)

        # Column 1: Color swatch (clickable to change color, shows HSV)
        # Pass callback to open HSV picker when clicked
        self.colorSwatch = ClickableColorSwatch(self, self.color, on_click_callback=self._open_hsv_picker)
        self.colorSwatch.colorChanged.connect(self._on_color_changed)
        layout.addWidget(self.colorSwatch)

        # Column 2: HSV Range Controls
        range_layout = QHBoxLayout()
        range_layout.setSpacing(4)

        # Integer validators
        h_validator = QIntValidator(0, 359, self)
        sv_validator = QIntValidator(0, 100, self)

        # Hue Min/Max
        self.hLabel = QLabel(self.tr("H (°):"), self)
        self.hLabel.setFont(self.font())
        range_layout.addWidget(self.hLabel)

        self.hMinEdit = QLineEdit(self)
        self.hMinEdit.setValidator(h_validator)
        # Absolute min degrees; text will be set in _update_inputs
        self.hMinEdit.setMinimumWidth(35)
        self.hMinEdit.setMaximumWidth(35)
        self.hMinEdit.setMinimumHeight(24)
        self.hMinEdit.setMaximumHeight(28)
        self.hMinEdit.editingFinished.connect(lambda: self._on_hue_bound_changed(self.hMinEdit, 'h_minus'))
        range_layout.addWidget(self.hMinEdit)

        h_sep = QLabel("-", self)
        range_layout.addWidget(h_sep)

        self.hPlusEdit = QLineEdit(self)
        self.hPlusEdit.setValidator(h_validator)
        # Absolute max degrees; text will be set in _update_inputs
        self.hPlusEdit.setMinimumWidth(35)
        self.hPlusEdit.setMaximumWidth(35)
        self.hPlusEdit.setMinimumHeight(24)
        self.hPlusEdit.setMaximumHeight(28)
        self.hPlusEdit.editingFinished.connect(lambda: self._on_hue_bound_changed(self.hPlusEdit, 'h_plus'))
        range_layout.addWidget(self.hPlusEdit)

        range_layout.addSpacing(8)

        # Saturation Min/Max (display as percentages)
        s_label = QLabel(self.tr("S (%):"), self)
        s_label.setFont(self.font())
        range_layout.addWidget(s_label)

        self.sMinEdit = QLineEdit(self)
        self.sMinEdit.setValidator(sv_validator)
        self.sMinEdit.setMinimumWidth(35)
        self.sMinEdit.setMaximumWidth(35)
        self.sMinEdit.setMinimumHeight(24)
        self.sMinEdit.setMaximumHeight(28)
        self.sMinEdit.editingFinished.connect(lambda: self._on_sv_bound_changed(self.sMinEdit, 's_minus'))
        range_layout.addWidget(self.sMinEdit)

        s_sep = QLabel("-", self)
        range_layout.addWidget(s_sep)

        self.sPlusEdit = QLineEdit(self)
        self.sPlusEdit.setValidator(sv_validator)
        self.sPlusEdit.setMinimumWidth(35)
        self.sPlusEdit.setMaximumWidth(35)
        self.sPlusEdit.setMinimumHeight(24)
        self.sPlusEdit.setMaximumHeight(28)
        self.sPlusEdit.editingFinished.connect(lambda: self._on_sv_bound_changed(self.sPlusEdit, 's_plus'))
        range_layout.addWidget(self.sPlusEdit)

        range_layout.addSpacing(8)

        # Value Min/Max (display as percentages)
        v_label = QLabel(self.tr("V (%):"), self)
        v_label.setFont(self.font())
        range_layout.addWidget(v_label)

        self.vMinEdit = QLineEdit(self)
        self.vMinEdit.setValidator(sv_validator)
        self.vMinEdit.setMinimumWidth(35)
        self.vMinEdit.setMaximumWidth(35)
        self.vMinEdit.setMinimumHeight(24)
        self.vMinEdit.setMaximumHeight(28)
        self.vMinEdit.editingFinished.connect(lambda: self._on_sv_bound_changed(self.vMinEdit, 'v_minus'))
        range_layout.addWidget(self.vMinEdit)

        v_sep = QLabel("-", self)
        range_layout.addWidget(v_sep)

        self.vPlusEdit = QLineEdit(self)
        self.vPlusEdit.setValidator(sv_validator)
        self.vPlusEdit.setMinimumWidth(35)
        self.vPlusEdit.setMaximumWidth(35)
        self.vPlusEdit.setMinimumHeight(24)
        self.vPlusEdit.setMaximumHeight(28)
        self.vPlusEdit.editingFinished.connect(lambda: self._on_sv_bound_changed(self.vPlusEdit, 'v_plus'))
        range_layout.addWidget(self.vPlusEdit)

        layout.addLayout(range_layout)

        # Column 3: Gradient display
        self.gradientWidget = ColorGradientWidget(self)
        self.gradientWidget.setMinimumHeight(35)
        self.gradientWidget.setMaximumHeight(35)
        self.gradientWidget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.gradientWidget)

        # Column 4: Delete button
        self.deleteButton = QPushButton(self)
        self.deleteButton.setObjectName("deleteButton")
        self.deleteButton.setMinimumSize(28, 28)
        self.deleteButton.setMaximumSize(28, 28)
        self.deleteButton.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.deleteButton.setIcon(qta.icon('fa6s.xmark', color='white'))
        self.deleteButton.setStyleSheet("""
            QPushButton#deleteButton {
                background-color: #d32f2f;
                color: white;
                border: 1px solid #b71c1c;
                border-radius: 3px;
                font-weight: bold;
            }
            QPushButton#deleteButton:hover {
                background-color: #f44336;
            }
            QPushButton#deleteButton:pressed {
                background-color: #b71c1c;
            }
        """)
        self.deleteButton.clicked.connect(lambda: self.delete_requested.emit(self))
        layout.addWidget(self.deleteButton)

    def _hsv_to_rgb(self, h, s, v):
        """Convert HSV (0-1 normalized) to RGB (0-255)."""
        color = QColor.fromHsvF(h, s, v)
        return (color.red(), color.green(), color.blue())

    def _calculate_gradient_colors(self):
        """Calculate min, mid, max RGB colors from HSV ranges for gradient display."""
        h, s, v = self._hsv_window['h'], self._hsv_window['s'], self._hsv_window['v']
        h_minus, h_plus = self._hsv_window['h_minus'], self._hsv_window['h_plus']
        s_minus, s_plus = self._hsv_window['s_minus'], self._hsv_window['s_plus']
        v_minus, v_plus = self._hsv_window['v_minus'], self._hsv_window['v_plus']

        # Calculate min HSV with wrapping for hue
        # Use modulo 1.0 to wrap hue around 0-360 degrees
        h_min = (h - h_minus) % 1.0
        s_min = max(0.0, min(1.0, s - s_minus))
        v_min = max(0.0, min(1.0, v - v_minus))

        # Mid HSV (center color)
        h_mid, s_mid, v_mid = h, s, v

        # Calculate max HSV with wrapping for hue
        h_max = (h + h_plus) % 1.0
        s_max = max(0.0, min(1.0, s + s_plus))
        v_max = max(0.0, min(1.0, v + v_plus))

        # Convert to RGB
        min_rgb = self._hsv_to_rgb(h_min, s_min, v_min)
        mid_rgb = self._hsv_to_rgb(h_mid, s_mid, v_mid)
        max_rgb = self._hsv_to_rgb(h_max, s_max, v_max)

        return min_rgb, mid_rgb, max_rgb

    def _open_hsv_picker(self):
        """Open the HSV color range picker dialog."""
        try:
            # Get current HSV values
            initial_hsv = (self._hsv_window['h'], self._hsv_window['s'], self._hsv_window['v'])
            initial_ranges = {
                'h_minus': self._hsv_window['h_minus'],
                'h_plus': self._hsv_window['h_plus'],
                's_minus': self._hsv_window['s_minus'],
                's_plus': self._hsv_window['s_plus'],
                'v_minus': self._hsv_window['v_minus'],
                'v_plus': self._hsv_window['v_plus']
            }

            # Open dialog
            dialog = ColorRangeDialog(None, initial_hsv, initial_ranges, self)

            if dialog.exec() == ColorRangeDialog.Accepted:
                hsv_data = dialog.get_hsv_ranges()

                # Save any custom colors that may have been modified
                custom_colors_service = get_custom_colors_service()
                custom_colors_service.sync_with_dialog()

                # Update HSV window data
                self._hsv_window = {k: float(hsv_data[k]) for k in RANGE_KEYS}
                self._hsv_window['h'] = _hue_fraction(self._hsv_window['h'])

                # Update color from HSV
                h, s, v = self._hsv_window['h'], self._hsv_window['s'], self._hsv_window['v']
                self.color = QColor.fromHsvF(h, s, v)

                # Update inputs
                self._update_inputs()

                # Update display
                self._update_display()
                self.changed.emit()
        except Exception:
            # Silently fail if there's an error
            pass

    def _on_color_changed(self, color):
        """Handle color swatch change - update HSV window."""
        self.color = color
        self._reset_window_to_color()

        # Update UI
        self._update_inputs()
        self._update_display()
        self.changed.emit()

    def _reset_window_to_color(self):
        """Centre the window on self.color with the default tolerance."""
        h, s, v, _ = self.color.getHsvF()
        self._hsv_window = {'h': _hue_fraction(h), 's': s, 'v': v, **ColorUtils.default_hsv_offsets()}

    def _on_hue_bound_changed(self, edit, key):
        """Handle a typed hue MIN ('h_minus') or MAX ('h_plus'), in absolute degrees.

        The offset is measured round the circle on that field's side of the
        centre. A bound more than half a turn away was typed on the wrong side
        of the centre and is held at the centre: reading it as a wrap - the
        mistake this replaces - turned a minimum typed just above the centre
        into a window of nearly every hue.
        """
        try:
            typed = max(0, min(359, int(edit.text())))
        except ValueError:
            self._update_inputs()
            return
        centre_deg = self._hsv_window['h'] * 360.0
        offset = ((centre_deg - typed) if key == 'h_minus' else (typed - centre_deg)) % 360.0
        if offset > 180.0:
            offset = 0.0
        self._hsv_window[key] = offset / 360.0
        self._update_inputs()
        self._update_display()
        self.changed.emit()

    def _on_sv_bound_changed(self, edit, key):
        """Handle a typed saturation or value MIN/MAX, in absolute percent.

        The offset is measured from the exact centre, so the bound used is
        exactly the value typed. Measuring from the centre rounded to a whole
        percent - the mistake this replaces - left a typed 100% short of full
        scale. A MIN above the centre, or a MAX below it, is held at the centre.
        """
        try:
            bound = max(0, min(100, int(edit.text()))) / 100.0
        except ValueError:
            self._update_inputs()
            return
        centre = self._hsv_window[key[0]]
        offset = (centre - bound) if key.endswith('_minus') else (bound - centre)
        self._hsv_window[key] = max(0.0, offset)
        self._update_inputs()
        self._update_display()
        self.changed.emit()

    def hue_is_ignored(self):
        """Whether this colour matches every hue: a white, grey or black
        centre in a row built with ignore_hue_when_achromatic."""
        return self._ignore_hue_when_achromatic and ColorUtils.is_achromatic(self._hsv_window['s'])

    def _update_inputs(self):
        """Update input field values from stored ranges as ABSOLUTE bounds."""
        w = self._hsv_window
        if self.hue_is_ignored():
            hint = self.tr("White, grey and black have no hue, so this colour matches every hue: "
                           "saturation and value alone define it.")
            for edit in (self.hMinEdit, self.hPlusEdit):
                edit.setText("")
                edit.setPlaceholderText(self.tr("any"))
                edit.setEnabled(False)
                edit.setToolTip(hint)
            self.hLabel.setToolTip(hint)
        else:
            centre_deg = w['h'] * 360.0
            self.hMinEdit.setText(str(int(round(centre_deg - w['h_minus'] * 360.0)) % 360))
            self.hPlusEdit.setText(str(int(round(centre_deg + w['h_plus'] * 360.0)) % 360))
            for edit in (self.hMinEdit, self.hPlusEdit):
                edit.setPlaceholderText("")
                edit.setEnabled(True)
                edit.setToolTip("")
            self.hLabel.setToolTip("")

        def pct(fraction):
            return str(max(0, min(100, int(round(fraction * 100)))))

        self.sMinEdit.setText(pct(w['s'] - w['s_minus']))
        self.sPlusEdit.setText(pct(w['s'] + w['s_plus']))
        self.vMinEdit.setText(pct(w['v'] - w['v_minus']))
        self.vPlusEdit.setText(pct(w['v'] + w['v_plus']))

    def _update_display(self):
        """Update the color swatch and gradient display."""
        # Update color swatch (block signals to avoid loop)
        if self.colorSwatch.getColor() != self.color:
            self.colorSwatch.blockSignals(True)
            self.colorSwatch.setColor(self.color)
            self.colorSwatch.blockSignals(False)

        # Always update HSV display on swatch to ensure it's shown consistently
        h, s, v = self._hsv_window['h'], self._hsv_window['s'], self._hsv_window['v']
        h_deg = int(round(h * 360))
        s_pct = int(round(s * 100))
        v_pct = int(round(v * 100))
        self.colorSwatch.setHSV(h_deg, s_pct, v_pct)

        # Calculate and update gradient
        min_rgb, mid_rgb, max_rgb = self._calculate_gradient_colors()
        self.gradientWidget.set_colors(min_rgb, mid_rgb, max_rgb)

    def set_color(self, color):
        """
        Set the target color and update HSV window.

        Args:
            color: QColor or tuple (r, g, b)
        """
        if isinstance(color, tuple):
            self.color = QColor(color[0], color[1], color[2])
        else:
            self.color = color

        self._reset_window_to_color()

        self._update_inputs()
        self._update_display()
        self.changed.emit()

    def get_color(self):
        """Get the target color as QColor."""
        return self.color

    def get_rgb(self):
        """Get the target color as RGB tuple."""
        return (self.color.red(), self.color.green(), self.color.blue())

    def get_hsv_ranges(self):
        """Get the HSV range data."""
        return self._hsv_window.copy()
