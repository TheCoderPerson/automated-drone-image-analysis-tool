"""The Viewer's side of the Measure tool.

The real, unbound Viewer methods run against a lightweight stand-in window
with a real QtImageViewer, following test_viewer_gsd_altitude.py's idiom,
so the dialog's lifecycle is exercised end to end without building the
whole results viewer.
"""

from unittest.mock import MagicMock

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow

from core.controllers.images.viewer.Viewer import Viewer
from core.services.GSDService import GSDService
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer


class _Settings:
    def __init__(self, **values):
        self.values = values

    def get_setting(self, key, default=None):
        return self.values.get(key, default)


class _Altitude:
    def __init__(self, feet=None):
        self.feet = feet

    def get_effective_altitude_for_current_image(self):
        return self.feet


class _StandInViewer(QMainWindow):
    """Carries the attributes the real Viewer methods under test touch."""

    aoi_creation_mode = False

    def __init__(self):
        super().__init__()
        self.resize(900, 700)
        self.messages = {'Estimated Average GSD': '1.5cm/px'}
        self.distance_unit = 'm'
        self.manual_gsd = None
        self.measure_dialog = None
        self.measure_dialog_open = False
        self.images = [{'path': '/x/a.jpg'}, {'path': '/x/b.jpg'}]
        self.current_image = 0
        self.current_gsd_service = None
        self.use_terrain_elevation = True
        self.altitude_controller = _Altitude()
        self.settings_service = _Settings(DistanceUnit='Meters')
        self.ui_style_controller = MagicMock()
        self.image_load_controller = MagicMock()
        self.logger = MagicMock()
        self.main_image = QtImageViewer(self)
        self.setCentralWidget(self.main_image)
        image = QImage(4000, 3000, QImage.Format_RGB32)
        image.fill(Qt.darkGray)
        self.main_image.setImage(image)

    # the real Viewer implementations, unmodified
    _open_measure_dialog = Viewer._open_measure_dialog
    _build_measure_context = Viewer._build_measure_context
    _refresh_measure_dialog = Viewer._refresh_measure_dialog
    _on_manual_gsd_changed = Viewer._on_manual_gsd_changed
    _on_measure_dialog_closed = Viewer._on_measure_dialog_closed
    _get_current_image_gsd = Viewer._get_current_image_gsd
    _viewer_distance_unit = staticmethod(Viewer._viewer_distance_unit)
    _viewer_temperature_unit = staticmethod(Viewer._viewer_temperature_unit)
    apply_display_preferences = Viewer.apply_display_preferences
    _apply_distance_unit_to_measure_dialog = Viewer._apply_distance_unit_to_measure_dialog

    def _close_help_dialog_if_open(self):
        pass

    def show_image(self, index, gsd_text, gsd_service=None):
        """What the load pipeline does for the parts the tool depends on."""
        self.current_image = index
        self.messages['Estimated Average GSD'] = gsd_text
        self.current_gsd_service = gsd_service
        self._refresh_measure_dialog()


@pytest.fixture
def window(qtbot):
    window = _StandInViewer()
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    return window


def _measure_1000_px(dialog, viewer):
    dialog.onImageClick(500.0, 500.0, viewer)
    dialog.onImageClick(1500.0, 500.0, viewer)
    return dialog.distance_display.text()


def test_the_tool_measures_each_image_at_its_own_scale(window):
    window._open_measure_dialog()
    dialog = window.measure_dialog
    assert _measure_1000_px(dialog, window.main_image) == '15.00 m'

    window.show_image(1, '4.2cm/px')

    assert dialog.gsd_input.text() == '4.20'
    assert _measure_1000_px(dialog, window.main_image) == '42.00 m'
    assert window.manual_gsd is None          # the image's GSD is never stored


def test_an_image_without_gsd_is_not_measured_with_the_last_one(window):
    window._open_measure_dialog()
    dialog = window.measure_dialog

    window.show_image(1, None)

    assert _measure_1000_px(dialog, window.main_image) == 'No GSD value'


def test_a_tilted_image_hands_the_tool_its_camera_model(window):
    service = GSDService(12.29, (4000, 3000), 60.0, 40, (17.3, 13.0))
    window._open_measure_dialog()

    window.show_image(1, '2.0cm/px', gsd_service=service)

    assert window.measure_dialog.context.gsd_service is service


def test_escape_closes_releases_and_disposes_of_the_dialog(window):
    viewer = window.main_image
    window._open_measure_dialog()
    dialog = window.measure_dialog
    QTest.keyClick(dialog.gsd_input, Qt.Key_Escape)

    assert window.measure_dialog is None
    assert window.measure_dialog_open is False
    window.ui_style_controller.update_measure_button_style.assert_called()
    assert not viewer._point_capture_active
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(dialog)

    # The left button box-zooms again, and the wheel zooms.
    zoom = viewer.getZoom()
    viewer._zoom_toward(QPoint(400, 300), 2.0)
    assert viewer.getZoom() > zoom


def test_reopening_after_escape_works(window):
    window._open_measure_dialog()
    QTest.keyClick(window.measure_dialog.gsd_input, Qt.Key_Escape)

    window._open_measure_dialog()

    assert window.measure_dialog is not None and window.measure_dialog.isVisible()
    assert window.main_image._point_capture_active
    window.measure_dialog.close()
    assert not window.main_image._point_capture_active


def test_a_typed_gsd_survives_reopening_until_reset(window):
    window._open_measure_dialog()
    dialog = window.measure_dialog
    dialog.gsd_input.selectAll()
    QTest.keyClicks(dialog.gsd_input, '3')
    assert window.manual_gsd == pytest.approx(3.0)
    dialog.close()

    window._open_measure_dialog()
    dialog = window.measure_dialog
    assert dialog.gsd_input.text() == '3.00'
    assert _measure_1000_px(dialog, window.main_image) == '30.00 m'

    dialog.gsd_reset_button.click()
    assert window.manual_gsd is None
    assert dialog.gsd_input.text() == '1.50'


def test_the_context_carries_the_altitude_override_and_terrain_choice(window):
    window.altitude_controller = _Altitude(feet=100.0)
    window.use_terrain_elevation = False
    window.current_image = 1

    context = window._build_measure_context()

    assert context.agl_override_m == pytest.approx(30.48)
    assert context.use_terrain is False
    assert context.image == {'path': '/x/b.jpg'}
    assert context.average_gsd_cm == 1.5


def test_no_override_means_the_images_own_altitude(window):
    assert window._build_measure_context().agl_override_m is None


@pytest.mark.parametrize('stored, unit', [
    ('Feet', 'ft'), ('Meters', 'm'), ('ft', 'ft'), ('m', 'm'),
    # labels the Preferences dialog stored under a translated UI
    ('Pies', 'ft'), ('Piedi', 'ft'), ('Voet', 'ft'),
    ('Metros', 'm'), ('Metri', 'm'), ('Meter', 'm'),
])
def test_any_stored_distance_unit_spelling_is_understood(stored, unit):
    assert Viewer._viewer_distance_unit(stored) == unit


def test_a_unit_change_reaches_the_open_tool(window):
    """Preferences pushes the new key; the measurement on screen switches unit."""
    window._open_measure_dialog()
    dialog = window.measure_dialog
    assert _measure_1000_px(dialog, window.main_image) == '15.00 m'

    window.apply_display_preferences(distance_unit='Feet')

    assert window.distance_unit == 'ft'
    assert dialog.distance_unit == 'ft'
    assert dialog.distance_display.text() == '49.21 ft'
    window.image_load_controller.refresh_display_preferences.assert_called_once_with()


def test_a_translated_label_still_reaches_the_open_tool(window):
    """A label an older build stored ('Pies') reads as Feet, not as metres."""
    window._open_measure_dialog()
    dialog = window.measure_dialog
    _measure_1000_px(dialog, window.main_image)

    window.apply_display_preferences(distance_unit='Pies')

    assert window.distance_unit == 'ft'
    assert dialog.distance_display.text() == '49.21 ft'


def test_a_unit_change_with_no_tool_open(window):
    window.distance_unit = 'ft'
    assert window.apply_display_preferences(distance_unit='Meters') is True
    assert window.distance_unit == 'm'
    window.logger.error.assert_not_called()
