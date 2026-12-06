"""MeasureDialog against a real QtImageViewer.

Covers the measure tool's lifecycle (every way of closing it releases the
viewer), navigation while it is open, per-image scale, the GSD field, the
overlay, and shadow mode's background estimate.
"""

import threading

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsItem

import core.services.shadow.ShadowHeightEstimator as shadow_codes
from core.services.GSDService import GSDService
from core.services.image.MeasurementService import MeasureContext
from core.services.shadow.ShadowEstimateRunner import ShadowEstimateRunner
from core.services.shadow.ShadowHeightEstimator import ShadowHeightResult
from core.views.images.viewer.dialogs.MeasureDialog import MeasureDialog
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer

WIDTH, HEIGHT = 4000, 3000


class _StubWindow:
    """Minimal viewer window; MagicMock would fake aoi_creation_mode truthy."""
    aoi_creation_mode = False


@pytest.fixture
def viewer(qtbot):
    viewer = QtImageViewer(_StubWindow())
    qtbot.addWidget(viewer)
    image = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
    image.fill(Qt.darkGray)
    viewer.setImage(image)
    viewer.resize(800, 600)
    viewer.show()
    qtbot.waitExposed(viewer)
    return viewer


@pytest.fixture(autouse=True)
def _drain_shadow_runner():
    """No estimate from one test may finish inside the next."""
    yield
    ShadowEstimateRunner.instance().wait_for_done(5000)
    QApplication.processEvents()


def _dialog(qtbot, viewer, manual_gsd=None, unit='m', context=None):
    dialog = MeasureDialog(None, viewer, manual_gsd, unit,
                           context=context if context is not None else MeasureContext(average_gsd_cm=2.0))
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    return dialog


def _overlay_items(viewer):
    return [item for item in viewer.scene.items() if item is not viewer._image]


def _measure(dialog, viewer, first, second):
    dialog.onImageClick(first[0], first[1], viewer)
    dialog.onImageClick(second[0], second[1], viewer)


def _viewport_point(viewer, x, y):
    return viewer.mapFromScene(QPointF(x, y))


def _wheel(viewer, delta=120):
    pos = QPointF(viewer.viewport().rect().center())
    event = QWheelEvent(pos, viewer.viewport().mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    viewer.wheelEvent(event)


# ---------------------------------------------------------------------------
# Closing: every route releases the viewer
# ---------------------------------------------------------------------------

def _close_with_escape(dialog):
    QTest.keyClick(dialog.gsd_input, Qt.Key_Escape)


def _close_with_button(dialog):
    dialog.close_button.click()


def _close_with_reject(dialog):
    dialog.reject()


def _close_with_close(dialog):
    dialog.close()


@pytest.mark.parametrize('close', [_close_with_escape, _close_with_button,
                                   _close_with_reject, _close_with_close])
def test_every_way_of_closing_releases_the_viewer(qtbot, viewer, close):
    dialog = _dialog(qtbot, viewer)
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert viewer._point_capture_active
    assert _overlay_items(viewer)

    close(dialog)
    QApplication.processEvents()

    assert not dialog.isVisible()
    assert not viewer._point_capture_active
    assert _overlay_items(viewer) == []
    # The hidden dialog no longer hears clicks.
    viewer.leftMouseButtonPressed.emit(700.0, 700.0, viewer)
    assert dialog.first_point is None
    assert _overlay_items(viewer) == []


def test_escape_hands_the_left_button_back_to_box_zoom(qtbot, viewer):
    """The field bug: after Escape the left button still placed points for
    the hidden dialog, and zoom and pan stayed off for the session."""
    dialog = _dialog(qtbot, viewer)
    _close_with_escape(dialog)
    QApplication.processEvents()

    pos = _viewport_point(viewer, 2000, 1500)
    QTest.mousePress(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, pos)

    assert viewer._isZooming
    QTest.mouseRelease(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    assert _overlay_items(viewer) == []


def test_finished_is_emitted_on_escape(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    with qtbot.waitSignal(dialog.finished, timeout=1000):
        _close_with_escape(dialog)


def test_teardown_runs_once(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    dialog.close()
    dialog.reject()        # a second close must not raise or re-disconnect
    dialog.done(0)
    assert dialog._torn_down


# ---------------------------------------------------------------------------
# Navigation while the dialog is open
# ---------------------------------------------------------------------------

def test_zoom_and_pan_stay_enabled_while_open(qtbot, viewer):
    before = (viewer.canZoom, viewer.canPan, viewer.regionZoomButton, viewer.panButton)
    dialog = _dialog(qtbot, viewer)

    assert (viewer.canZoom, viewer.canPan, viewer.regionZoomButton, viewer.panButton) == before
    zoom = viewer.getZoom()
    _wheel(viewer)
    assert viewer.getZoom() > zoom

    dialog.close()
    assert (viewer.canZoom, viewer.canPan, viewer.regionZoomButton, viewer.panButton) == before


def test_left_clicks_place_points_through_the_real_event_path(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    stack = list(viewer.zoomStack)

    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_point(viewer, 1000, 1000))
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_point(viewer, 3000, 1000))

    assert dialog.first_point is not None and dialog.second_point is not None
    assert dialog.distance_display.text().endswith(' m')
    assert viewer.zoomStack == stack      # no box zoom happened


def test_control_scheme_change_while_open_is_not_undone_on_close(qtbot, viewer):
    """The dialog used to restore the button mapping it saved on open, so a
    scheme switched in Preferences meanwhile ended with both box zoom and
    pan on the left button."""
    dialog = _dialog(qtbot, viewer)
    viewer.set_control_scheme('standard')

    dialog.close()

    assert viewer.regionZoomButton is None
    assert viewer.panButton == Qt.LeftButton


def test_standard_scheme_click_places_points(qtbot, viewer):
    viewer.set_control_scheme('standard')
    dialog = _dialog(qtbot, viewer)

    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_point(viewer, 1000, 1000))
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_point(viewer, 3000, 1000))

    assert dialog.second_point is not None


# ---------------------------------------------------------------------------
# Scale: per image, tilt-aware
# ---------------------------------------------------------------------------

def test_distance_uses_the_images_gsd(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=1.5))
    assert dialog.gsd_input.text() == '1.50'

    _measure(dialog, viewer, (500, 500), (1500, 500))

    assert dialog.distance_display.text() == '15.00 m'


def test_a_new_image_brings_its_own_gsd(qtbot, viewer):
    """The field bug: the tool measured every image with the GSD of the one
    it was opened on."""
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=1.5))
    _measure(dialog, viewer, (500, 500), (1500, 500))

    dialog.set_context(MeasureContext(average_gsd_cm=4.2))

    assert dialog.first_point is None          # points belonged to the old image
    assert _overlay_items(viewer) == []
    assert dialog.gsd_input.text() == '4.20'
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert dialog.distance_display.text() == '42.00 m'


def test_tilted_frame_is_measured_with_the_camera_model(qtbot, viewer):
    service = GSDService(12.29, (WIDTH, HEIGHT), 60.0, 40, (17.3, 13.0))
    average = service.compute_average_gsd()
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=average, gsd_service=service))

    _measure(dialog, viewer, (1800, 300), (2200, 300))      # near the top: far away
    top = dialog.last_ground_length.length_cm
    _measure(dialog, viewer, (1800, 2700), (2200, 2700))    # near the bottom: close
    bottom = dialog.last_ground_length.length_cm

    assert top == pytest.approx(service.compute_ground_length(300, 1800, 300, 2200) * 100)
    assert top > bottom * 1.2
    assert '40°' in dialog.gsd_hint.text()


def test_image_without_gsd_says_so(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, context=MeasureContext())

    assert dialog.gsd_input.text() == ''
    assert 'no GSD' in dialog.gsd_hint.text()
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert dialog.distance_display.text() == 'No GSD value'


def test_unit_change_rerenders_the_measurement(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=2.0))
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert dialog.distance_display.text() == '20.00 m'

    dialog.set_distance_unit('ft')

    assert dialog.distance_display.text() == '65.62 ft'


# ---------------------------------------------------------------------------
# The GSD field
# ---------------------------------------------------------------------------

def _type_gsd(qtbot, dialog, text):
    dialog.gsd_input.selectAll()
    QTest.keyClick(dialog.gsd_input, Qt.Key_Delete)
    if text:
        QTest.keyClicks(dialog.gsd_input, text)


def test_typed_gsd_overrides_every_image_until_reset(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=2.0))
    emitted = []
    dialog.manualGsdChanged.connect(emitted.append)

    _type_gsd(qtbot, dialog, '3')
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert emitted[-1] == pytest.approx(3.0)
    assert dialog.distance_display.text() == '30.00 m'
    assert dialog.gsd_reset_button.isEnabled()

    dialog.set_context(MeasureContext(average_gsd_cm=4.2))
    assert dialog.gsd_input.text() == '3'                 # still the operator's
    _measure(dialog, viewer, (500, 500), (1500, 500))
    assert dialog.distance_display.text() == '30.00 m'

    dialog.gsd_reset_button.click()
    assert emitted[-1] is None
    assert dialog.gsd_input.text() == '4.20'
    assert dialog.distance_display.text() == '42.00 m'
    assert not dialog.gsd_reset_button.isEnabled()


def test_comma_decimal_is_accepted(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    _type_gsd(qtbot, dialog, '2,5')
    assert dialog.manual_gsd == pytest.approx(2.5)


@pytest.mark.parametrize('text', ['abc', '-1', '0', 'inf', '1e3'])
def test_invalid_gsd_measures_nothing_and_says_why(qtbot, viewer, text):
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=2.0))
    _measure(dialog, viewer, (500, 500), (1500, 500))

    _type_gsd(qtbot, dialog, text)

    assert dialog.distance_display.text() == 'Invalid GSD'
    assert 'Not a valid GSD' in dialog.gsd_hint.text()
    assert dialog.manual_gsd is None
    assert dialog.distance_text_item is None


def test_clearing_the_field_returns_to_the_images_gsd(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, manual_gsd=3.0, context=MeasureContext(average_gsd_cm=2.0))
    emitted = []
    dialog.manualGsdChanged.connect(emitted.append)
    assert dialog.gsd_input.text() == '3.00'

    _type_gsd(qtbot, dialog, '')
    assert emitted == [None]
    dialog.gsd_input.editingFinished.emit()

    assert dialog.gsd_input.text() == '2.00'
    assert dialog.manual_gsd is None


def test_enter_in_the_gsd_field_presses_no_button(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    _measure(dialog, viewer, (500, 500), (1500, 500))

    QTest.keyClick(dialog.gsd_input, Qt.Key_Return)

    assert dialog.isVisible()
    assert dialog.second_point is not None


# ---------------------------------------------------------------------------
# Clicks, rubber band and overlay
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('x, y', [(-10, 50), (50, -10), (WIDTH + 5, 50), (50, HEIGHT + 5)])
def test_clicks_off_the_image_are_ignored(qtbot, viewer, x, y):
    dialog = _dialog(qtbot, viewer)

    dialog.onImageClick(x, y, viewer)

    assert dialog.first_point is None
    assert _overlay_items(viewer) == []


def test_the_top_left_pixel_is_a_real_point(qtbot, viewer):
    dialog = _dialog(qtbot, viewer, context=MeasureContext(average_gsd_cm=1.0))

    _measure(dialog, viewer, (0.0, 0.0), (0.0, 100.0))

    assert dialog.distance_display.text() == '1.00 m'


def test_rubber_band_follows_the_cursor_and_hides_off_image(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    dialog.onImageClick(500.0, 500.0, viewer)

    dialog.onMouseMove(QPoint(100, 200))
    band = dialog.temp_line_item
    assert band.isVisible()
    assert band.line().p2() == QPointF(100.5, 200.5)   # the pixel's centre

    dialog.onMouseMove(QPoint(-1, -1))                 # cursor left the image
    assert not band.isVisible()
    assert band.line().p2() == QPointF(100.5, 200.5)   # never dragged to (-1, -1)

    dialog.onMouseMove(QPoint(300, 400))
    assert dialog.temp_line_item is band               # updated in place
    assert band.isVisible()


def test_overlay_keeps_its_screen_size_at_any_zoom(qtbot, viewer):
    dialog = _dialog(qtbot, viewer)
    _measure(dialog, viewer, (500, 500), (1500, 500))

    for item in (dialog.point1_item, dialog.point2_item, dialog.distance_text_item):
        assert item.flags() & QGraphicsItem.ItemIgnoresTransformations
    assert dialog.line_item.pen().isCosmetic()

    items = set(_overlay_items(viewer))
    viewer.zoomToArea((1000, 500), 4)
    assert set(_overlay_items(viewer)) == items      # nothing rebuilt on zoom


# ---------------------------------------------------------------------------
# Shadow mode
# ---------------------------------------------------------------------------

def _ok_result():
    return ShadowHeightResult(
        confidence='ok', height_m=4.2, sigma_m=0.3, sun_elev_deg=45.0, sun_az_deg=180.0,
        measured_shadow_az_deg=0.5, delta_az_deg=0.5, horizontal_dist_m=4.2,
        elev_delta_m=0.0, dem_source='terrain', terrain_resolution_m=1.0)


def _azimuth_rejection():
    result = ShadowHeightResult(confidence='rejected', sun_elev_deg=45.0, sun_az_deg=180.0)
    result.rejection_code = shadow_codes.REJECT_AZIMUTH_MISMATCH
    result.rejection_params = {'delta': 40.0, 'sun_az': 180.0}
    result.rejection_reason = 'Drawn line is +40.0° off'
    result.azimuth_override_available = True
    return result


class _FakeEstimator:
    """Records how it was called; answers from a queue of results."""

    def __init__(self, *results, gate=None):
        self.results = list(results)
        self.calls = []
        self.gate = gate

    def estimate(self, image, base_px, tip_px, **kwargs):
        self.calls.append({'image': image, 'base': base_px, 'tip': tip_px,
                           'thread': threading.get_ident(), **kwargs})
        if self.gate is not None:
            self.gate.wait(5)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def _shadow_dialog(qtbot, viewer, estimator, **context):
    context.setdefault('image', {'path': '/fake/DJI_0001.JPG'})
    dialog = _dialog(qtbot, viewer, context=MeasureContext(**context))
    dialog.shadow_mode_checkbox.setChecked(True)
    dialog.shadow_estimator = estimator
    return dialog


def test_shadow_estimate_runs_off_the_gui_thread(qtbot, viewer):
    estimator = _FakeEstimator(_ok_result())
    dialog = _shadow_dialog(qtbot, viewer, estimator)

    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000):
        _measure(dialog, viewer, (1000, 1000), (1000, 1200))
        assert dialog.shadow_height_display.text() == 'Estimating…'

    assert estimator.calls[0]['thread'] != threading.get_ident()
    assert dialog.shadow_height_display.text() == '4.20 m ± 30.0 cm'


def test_shadow_estimate_uses_the_viewers_altitude_and_terrain_choice(qtbot, viewer):
    """The override and the Wingtra AGL size every other surface; the shadow
    estimate used to ignore both."""
    estimator = _FakeEstimator(_ok_result())
    dialog = _shadow_dialog(qtbot, viewer, estimator, agl_override_m=91.44, use_terrain=False)

    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000):
        _measure(dialog, viewer, (1000, 1000), (1000, 1200))

    call = estimator.calls[0]
    assert call['agl_override_m'] == pytest.approx(91.44)
    assert call['use_terrain'] is False
    assert call['base'] == (1000.0, 1000.0) and call['tip'] == (1000.0, 1200.0)
    assert call['image'] == {'path': '/fake/DJI_0001.JPG'}


def test_use_anyway_keeps_the_base_and_tip_labels(qtbot, viewer):
    estimator = _FakeEstimator(_azimuth_rejection(), _ok_result())
    dialog = _shadow_dialog(qtbot, viewer, estimator)
    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000):
        _measure(dialog, viewer, (1000, 1000), (1000, 1200))
    labels = list(dialog._shadow_point_labels)
    rejected_overlay = list(dialog.shadow_graphics)
    assert len(labels) == 2
    assert dialog.shadow_override_button.isVisibleTo(dialog)

    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000):
        dialog.shadow_override_button.click()

    assert estimator.calls[1]['allow_azimuth_override'] is True
    assert all(label.scene() is viewer.scene for label in labels)
    assert all(item.scene() is None for item in rejected_overlay)
    assert dialog.shadow_graphics and all(item.scene() is viewer.scene for item in dialog.shadow_graphics)
    assert not dialog.shadow_override_button.isVisibleTo(dialog)


def test_shadow_markers_keep_their_colour_when_zooming(qtbot, viewer):
    """Zooming rebuilt every marker as a red length marker and the line green."""
    estimator = _FakeEstimator(_ok_result())
    dialog = _shadow_dialog(qtbot, viewer, estimator)
    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000):
        _measure(dialog, viewer, (1000, 1000), (1000, 1200))
    gold = dialog.line_item.pen().color()

    viewer.zoomToArea((1000, 1100), 6)

    assert dialog.point1_item.brush().color() == gold
    assert dialog.point2_item.pen().color() == gold
    assert dialog.line_item.pen().color() == gold


def test_a_stale_estimate_is_not_shown(qtbot, viewer):
    gate = threading.Event()
    estimator = _FakeEstimator(_ok_result(), gate=gate)
    dialog = _shadow_dialog(qtbot, viewer, estimator)
    shown = []
    dialog.shadowEstimateFinished.connect(shown.append)
    _measure(dialog, viewer, (1000, 1000), (1000, 1200))
    assert dialog.shadow_estimate_pending

    dialog.clearMeasurement()             # the operator moved on
    gate.set()
    ShadowEstimateRunner.instance().wait_for_done(5000)
    qtbot.wait(50)

    assert shown == []
    assert dialog.shadow_height_display.text() == '--'
    assert dialog.shadow_graphics == []


def test_closing_mid_estimate_is_safe(qtbot, viewer):
    gate = threading.Event()
    estimator = _FakeEstimator(_ok_result(), gate=gate)
    dialog = _shadow_dialog(qtbot, viewer, estimator)
    shown = []
    dialog.shadowEstimateFinished.connect(shown.append)
    _measure(dialog, viewer, (1000, 1000), (1000, 1200))

    dialog.close()
    gate.set()
    ShadowEstimateRunner.instance().wait_for_done(5000)
    qtbot.wait(50)

    assert shown == []
    assert _overlay_items(viewer) == []


def test_a_failed_estimate_is_reported(qtbot, viewer):
    estimator = _FakeEstimator(RuntimeError('DEM exploded'))
    dialog = _shadow_dialog(qtbot, viewer, estimator)

    with qtbot.waitSignal(dialog.shadowEstimateFinished, timeout=5000) as blocker:
        _measure(dialog, viewer, (1000, 1000), (1000, 1200))

    assert blocker.args == [None]
    assert dialog.shadow_height_display.text() == 'Estimate failed'


def test_shadow_without_image_metadata(qtbot, viewer):
    dialog = _shadow_dialog(qtbot, viewer, _FakeEstimator(), image=None)
    _measure(dialog, viewer, (1000, 1000), (1000, 1200))
    assert dialog.shadow_height_display.text() == 'Image metadata unavailable'
    assert not dialog.shadow_estimate_pending


# ---------------------------------------------------------------------------
# Shadow text goes through translation
# ---------------------------------------------------------------------------

_ALL_REJECTIONS = [
    (shadow_codes.REJECT_EXIF_UNREADABLE, {'error': 'x'}),
    (shadow_codes.REJECT_CAPTURE_TIME_UNRESOLVED, {}),
    (shadow_codes.REJECT_IMAGE_UNREADABLE, {'error': 'x'}),
    (shadow_codes.REJECT_NO_GPS, {'point': 'base'}),
    (shadow_codes.REJECT_NO_CAMERA_PROFILE, {'point': 'base', 'camera': 'DJI / M3T'}),
    (shadow_codes.REJECT_NO_CAMERA_PROFILE, {'point': 'base', 'camera': ''}),
    (shadow_codes.REJECT_AIRFRAME_NO_AGL, {'point': 'base'}),
    (shadow_codes.REJECT_NO_ALTITUDE, {'point': 'base'}),
    (shadow_codes.REJECT_PITCH_ABOVE_HORIZON, {'point': 'base', 'pitch': 5.0}),
    (shadow_codes.REJECT_MISSED_GROUND, {'point': shadow_codes.POINT_BASE}),
    (shadow_codes.REJECT_MISSED_GROUND, {'point': shadow_codes.POINT_TIP}),
    (shadow_codes.REJECT_SAME_GROUND_POINT, {}),
    (shadow_codes.REJECT_SUN_TOO_LOW, {'elevation': 3.0}),
    (shadow_codes.REJECT_SUN_TOO_HIGH, {'elevation': 88.0}),
    (shadow_codes.REJECT_AZIMUTH_MISMATCH, {'delta': 40.0, 'sun_az': 180.0}),
    (shadow_codes.REJECT_NON_POSITIVE_HEIGHT, {'height_m': -1.0}),
]


def _translating(dialog):
    """Make tr() mark its output, so untranslated text is easy to spot."""
    dialog.tr = lambda text: f'«{text}»'
    return dialog


@pytest.mark.parametrize('code, params', _ALL_REJECTIONS)
def test_every_rejection_is_translated(qtbot, viewer, code, params):
    dialog = _translating(_dialog(qtbot, viewer))
    result = ShadowHeightResult(confidence='rejected', rejection_reason='ENGLISH',
                                rejection_code=code, rejection_params=params)

    text = dialog._rejection_text(result)

    assert text.startswith('«') and 'ENGLISH' not in text


@pytest.mark.parametrize('code, params', [
    (shadow_codes.WARN_NO_DEM, {}),
    (shadow_codes.WARN_AZIMUTH_OVERRIDE, {'delta': 20.0}),
    (shadow_codes.WARN_AZIMUTH, {'delta': 8.0}),
])
def test_every_warning_is_translated(qtbot, viewer, code, params):
    dialog = _translating(_dialog(qtbot, viewer))
    result = ShadowHeightResult(confidence='warning', warnings=['ENGLISH'],
                                warning_codes=[(code, params)])

    texts = dialog._warning_texts(result)

    assert len(texts) == 1 and texts[0].startswith('«')


def test_result_details_and_image_label_are_translated(qtbot, viewer):
    dialog = _translating(_dialog(qtbot, viewer))
    dialog.first_point, dialog.second_point = QPointF(10, 10), QPointF(10, 50)

    dialog._render_shadow_result_in_dialog(_ok_result())

    for line in dialog.shadow_details.text().split('\n'):
        assert line.startswith('«'), line
    assert dialog._build_image_label_text(_ok_result()).startswith('«')
