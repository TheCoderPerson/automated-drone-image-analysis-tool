"""Person Size Reference and Measure against a real QtImageViewer.

The two tools share the image viewer: both put items in its scene, both take
its mouse input, and both change how its buttons behave while they are open.
These tests drive real key and mouse events through a real viewer, because
the faults they guard against lived in that sharing and were invisible to
tests that stubbed the viewer out:

* Escape closed either dialog without handing the viewer back;
* with Measure open, dragging a person handle also started a measurement;
* with Measure open, shadow-trace clicks also placed measurement points.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtCore
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from core.services.SettingsService import SettingsService
from core.views.images.viewer.dialogs import PersonReferenceDialog as dialog_module
from core.views.images.viewer.dialogs.MeasureDialog import MeasureDialog
from core.views.images.viewer.dialogs.PersonReferenceDialog import PersonReferenceDialog
from core.views.images.viewer.widgets.QtImageViewer import QtImageViewer

LAT, LON = 36.8, -118.2
IMAGE_W, IMAGE_H = 869, 579


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    """Redirect every SettingsService in this test to a temp INI file."""
    ini = str(tmp_path / "settings.ini")
    real_qsettings = QtCore.QSettings

    def factory(*args, **kwargs):
        return real_qsettings(ini, real_qsettings.IniFormat)

    monkeypatch.setattr('core.services.SettingsService.QtCore.QSettings', factory)
    return SettingsService()


@pytest.fixture
def sun_metadata(monkeypatch):
    """Resolve GPS and capture time for any path without touching disk."""
    monkeypatch.setattr(dialog_module, 'MetaDataHelper', SimpleNamespace(
        get_exif_data_piexif=lambda path: {},
        get_xmp_data=lambda path, parse=True: None))
    monkeypatch.setattr(dialog_module, 'LocationInfo', SimpleNamespace(
        get_gps=lambda exif_data: {'latitude': LAT, 'longitude': LON}))
    monkeypatch.setattr(
        dialog_module, 'resolve_capture_utc',
        lambda exif, xmp, lat=None, lon=None: (
            datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc), 'gps'))


class _Window:
    """Viewer host stand-in; a MagicMock would fake aoi_creation_mode truthy."""
    aoi_creation_mode = False


@pytest.fixture
def viewer(app, qtbot):
    image_viewer = QtImageViewer(_Window())
    qtbot.addWidget(image_viewer)
    image_viewer.resize(800, 600)
    image = QImage(IMAGE_W, IMAGE_H, QImage.Format_RGB888)
    image.fill(Qt.gray)
    image_viewer.setImage(image)
    image_viewer.show()
    qtbot.waitExposed(image_viewer)
    return image_viewer


def _image_service(agl_m=40.0):
    return SimpleNamespace(
        get_camera_intrinsics=lambda: {'focal_length_mm': 50.0,
                                       'sensor_width_mm': 36.0,
                                       'sensor_height_mm': 24.0},
        get_relative_altitude=lambda unit: agl_m,
        get_working_altitude_m=lambda use_terrain=True, **_kw: agl_m,
        get_camera_pitch=lambda: -90.0,
        get_camera_yaw=lambda: 0.0,
        img_array=np.zeros((IMAGE_H, IMAGE_W, 3), dtype=np.uint8),
    )


def _person_dialog(qtbot, viewer):
    dialog = PersonReferenceDialog(None, viewer, _image_service(), 'x.jpg', 'ft')
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    return dialog


def _measure_dialog(qtbot, viewer):
    dialog = MeasureDialog(None, viewer, 2.0, 'ft')
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    return dialog


def _overlay_items(viewer):
    """Scene items other than the image itself."""
    return [item for item in viewer.scene.items() if item is not viewer._image]


def _drag(viewer, start, end, steps=6):
    viewport = viewer.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, start)
    for i in range(1, steps + 1):
        QTest.mouseMove(viewport, QPoint(
            start.x() + (end.x() - start.x()) * i // steps,
            start.y() + (end.y() - start.y()) * i // steps))
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, end)


# ---------------------------------------------------------------------------
# Escape hands the viewer back, exactly like the Close button
# ---------------------------------------------------------------------------

def test_escape_removes_the_person_overlay_from_the_scene(
        qtbot, isolated_settings, sun_metadata, viewer):
    """Escape is reject(), which never produces a closeEvent. The overlay
    used to stay in the scene with no dialog left to remove it."""
    dialog = _person_dialog(qtbot, viewer)
    finished = []
    dialog.finished.connect(lambda *_: finished.append(True))  # the Viewer's cue
    assert len(_overlay_items(viewer)) >= 5  # anchor, handle, shadow, poses

    QTest.keyClick(dialog, Qt.Key_Escape)

    assert not dialog.isVisible()
    assert finished == [True]
    assert _overlay_items(viewer) == []
    assert dialog.anchor_item is None


def test_close_button_removes_the_person_overlay_from_the_scene(
        qtbot, isolated_settings, sun_metadata, viewer):
    dialog = _person_dialog(qtbot, viewer)
    assert _overlay_items(viewer)

    dialog.close_button.click()

    assert not dialog.isVisible()
    assert _overlay_items(viewer) == []


def test_escape_during_a_trace_gives_the_left_button_back(
        qtbot, isolated_settings, sun_metadata, viewer):
    """Mid-trace the viewer is in point-capture mode. Escaping out of the
    dialog used to leave it there: left-drag zoom dead until restart."""
    dialog = _person_dialog(qtbot, viewer)
    dialog.trace_shadow_button.click()
    assert viewer._point_capture_active is True
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(300, 300))
    assert len(dialog._trace_items) == 1   # first trace marker is in the scene

    QTest.keyClick(dialog, Qt.Key_Escape)

    assert not dialog.isVisible()
    assert viewer._point_capture_active is False
    assert _overlay_items(viewer) == []

    # And the left button really is region zoom again.
    _drag(viewer, QPoint(200, 200), QPoint(500, 420))
    assert len(viewer.zoomStack) == 1


def test_teardown_is_safe_to_repeat(qtbot, isolated_settings, sun_metadata,
                                    viewer):
    """Closing a visible dialog tears down from closeEvent and again from
    the reject() that closeEvent issues; a later stray call must be inert."""
    dialog = _person_dialog(qtbot, viewer)
    dialog.trace_shadow_button.click()

    dialog.close()
    dialog._teardown()
    dialog.done(0)

    assert viewer._point_capture_active is False
    assert _overlay_items(viewer) == []


def test_a_second_tool_keeps_its_capture_when_the_first_closes(
        qtbot, isolated_settings, sun_metadata, viewer):
    """A dialog that never armed a trace must not end someone else's
    capture on its way out."""
    dialog = _person_dialog(qtbot, viewer)
    viewer.begin_point_capture()           # armed by another consumer

    QTest.keyClick(dialog, Qt.Key_Escape)

    assert viewer._point_capture_active is True
    viewer.end_point_capture()


def test_escape_hands_the_left_button_back_after_measure(qtbot, isolated_settings,
                                                         viewer):
    """Measure takes the left button for its points while open (point
    capture; zoom and pan keep working). Escape used to leave the viewer
    capturing - and the measurement drawn - for the rest of the session."""
    region_zoom_button = viewer.regionZoomButton
    dialog = _measure_dialog(qtbot, viewer)
    assert viewer._point_capture_active
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(300, 300))
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(400, 340))
    assert _overlay_items(viewer)          # the measurement is drawn

    QTest.keyClick(dialog, Qt.Key_Escape)

    assert not dialog.isVisible()
    assert not viewer._point_capture_active
    assert viewer.canZoom is True and viewer.canPan is True
    assert viewer.regionZoomButton == region_zoom_button
    assert _overlay_items(viewer) == []

    # Clicks on the image no longer reach the closed dialog.
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(350, 320))
    assert dialog.first_point is None


def test_measure_close_does_not_clobber_a_later_change(qtbot, isolated_settings,
                                                       viewer):
    """The teardown runs once: a second pass (closeEvent then reject) must
    not re-apply settings another tool has changed in between."""
    dialog = _measure_dialog(qtbot, viewer)

    dialog._teardown()
    viewer.canZoom = False                 # someone else's decision
    dialog.close()

    assert viewer.canZoom is False
    viewer.canZoom = True


# ---------------------------------------------------------------------------
# With Measure open, the person tool's input stays the person tool's
# ---------------------------------------------------------------------------

def test_dragging_a_person_handle_does_not_start_a_measurement(
        qtbot, isolated_settings, sun_metadata, viewer):
    person = _person_dialog(qtbot, viewer)
    measure = _measure_dialog(qtbot, viewer)
    start_scene = person.anchor_item.pos()
    start = viewer.mapFromScene(start_scene)

    _drag(viewer, start, QPoint(start.x() + 80, start.y()))

    assert person.anchor_item.pos().x() - start_scene.x() > 40   # it moved
    assert measure.first_point is None
    assert measure.measuring is False


def test_clicking_the_image_still_measures_with_the_person_tool_open(
        qtbot, isolated_settings, sun_metadata, viewer):
    """Only presses on the handles are withheld; the rest of the image
    still measures."""
    person = _person_dialog(qtbot, viewer)
    measure = _measure_dialog(qtbot, viewer)
    anchor = viewer.mapFromScene(person.anchor_item.pos())
    away = QPoint(anchor.x() - 250, anchor.y() - 150)

    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier, away)

    assert measure.first_point is not None


def test_trace_clicks_do_not_place_measure_points(
        qtbot, isolated_settings, sun_metadata, viewer):
    person = _person_dialog(qtbot, viewer)
    measure = _measure_dialog(qtbot, viewer)
    person.trace_shadow_button.click()

    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(300, 300))
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(260, 240))

    assert person._trace_override_utc is not None    # the trace completed
    assert measure.first_point is None
    assert measure.second_point is None

    # The trace is over: the next click is Measure's again.
    QTest.mouseClick(viewer.viewport(), Qt.LeftButton, Qt.NoModifier,
                     QPoint(120, 120))
    assert measure.first_point is not None


@pytest.mark.parametrize('scheme', ['classic', 'standard'])
def test_person_handle_drag_never_zooms_or_pans(qtbot, isolated_settings,
                                                sun_metadata, viewer, scheme):
    """Baseline for both control schemes, with no other tool open."""
    viewer.set_control_scheme(scheme)
    person = _person_dialog(qtbot, viewer)
    start_scene = person.anchor_item.pos()
    start = viewer.mapFromScene(start_scene)

    _drag(viewer, start, QPoint(start.x() + 120, start.y() + 60))

    assert person.anchor_item.pos().x() - start_scene.x() > 50
    assert viewer.zoomStack == []


# ---------------------------------------------------------------------------
# Opening the tool leaves an ordinary view alone
# ---------------------------------------------------------------------------

def test_opening_on_drone_imagery_keeps_the_fit_view(app, qtbot,
                                                     isolated_settings,
                                                     sun_metadata):
    """Mavic 3E wide frame at 80 m, fitted to a 1500 px viewer: the person
    is ~23 screen px long. Opening the tool used to replace the operator's
    view with a ~10x zoom here."""
    image_viewer = QtImageViewer(_Window())
    qtbot.addWidget(image_viewer)
    image_viewer.resize(1500, 1000)
    image = QImage(5280, 3956, QImage.Format_RGB888)
    image.fill(Qt.gray)
    image_viewer.setImage(image)
    image_viewer.show()
    qtbot.waitExposed(image_viewer)
    service = SimpleNamespace(
        get_camera_intrinsics=lambda: {'focal_length_mm': 12.29,
                                       'sensor_width_mm': 17.3,
                                       'sensor_height_mm': 13.0},
        get_relative_altitude=lambda unit: 80.0,
        get_working_altitude_m=lambda use_terrain=True, **_kw: 80.0,
        get_camera_pitch=lambda: -90.0,
        get_camera_yaw=lambda: 0.0,
        img_array=np.zeros((3956, 5280, 3), dtype=np.uint8),
    )

    dialog = PersonReferenceDialog(None, image_viewer, service, 'x.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert image_viewer.zoomStack == []
    assert dialog.status_label.isHidden()
