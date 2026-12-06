"""Tests for PersonReferenceDialog settings persistence.

The dialog is constructed with a null-camera mock so no perspective
projection or scene rendering happens; only the settings-restore/persist
behaviour is exercised. QSettings is redirected to a temp INI file so the
test never touches the real user settings.
"""

from unittest.mock import MagicMock

import pytest
from PySide6 import QtCore

from core.services.SettingsService import SettingsService
from core.views.images.viewer.dialogs.PersonReferenceDialog import (
    PersonReferenceDialog,
    SETTING_SIZE_KEY,
    SETTING_SHOW_STANDING,
    SETTING_SHOW_RECUMBENT,
    SETTING_SHOW_SITTING,
    SETTING_SHOW_SHADOWS,
    SETTING_USE_TERRAIN,
)


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    """Redirect every SettingsService in this test to a temp INI file."""
    ini = str(tmp_path / "settings.ini")
    real_qsettings = QtCore.QSettings  # capture before patching

    def factory(*args, **kwargs):
        return real_qsettings(ini, real_qsettings.IniFormat)

    monkeypatch.setattr(
        'core.services.SettingsService.QtCore.QSettings', factory)
    return SettingsService()


def _make_dialog(qtbot):
    """Build the dialog with a mock image service that yields no camera."""
    image_service = MagicMock()
    image_service.get_camera_intrinsics.return_value = None  # -> camera is None
    viewer = MagicMock()
    dialog = PersonReferenceDialog(
        None, viewer, image_service, 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)
    return dialog


def test_restores_saved_settings(app, qtbot, isolated_settings):
    isolated_settings.set_setting(SETTING_SIZE_KEY, 'child')
    isolated_settings.set_setting(SETTING_SHOW_STANDING, False)
    isolated_settings.set_setting(SETTING_SHOW_RECUMBENT, False)
    isolated_settings.set_setting(SETTING_SHOW_SITTING, True)
    isolated_settings.set_setting(SETTING_SHOW_SHADOWS, False)
    isolated_settings.set_setting(SETTING_USE_TERRAIN, False)

    dialog = _make_dialog(qtbot)

    assert dialog.size_combo.currentData() == 'child'
    assert dialog.standing_check.isChecked() is False
    assert dialog.recumbent_check.isChecked() is False
    assert dialog.sitting_check.isChecked() is True
    assert dialog.shadow_check.isChecked() is False
    assert dialog.terrain_check.isChecked() is False


def test_defaults_when_nothing_saved(app, qtbot, isolated_settings):
    dialog = _make_dialog(qtbot)
    # Matches the historical widget defaults.
    assert dialog.size_combo.currentData() == 'average_adult'
    assert dialog.standing_check.isChecked() is True
    assert dialog.recumbent_check.isChecked() is True
    assert dialog.sitting_check.isChecked() is False
    assert dialog.shadow_check.isChecked() is True
    assert dialog.terrain_check.isChecked() is True


def test_default_anchor_is_current_view_center(app, qtbot, isolated_settings):
    """The overlay opens where the user is looking, not at the image centre
    (field report: opening while zoomed to an AOI panned the view away)."""
    from types import SimpleNamespace as _NS
    from core.services.CameraModel import CameraModel

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    dialog.image_viewer.viewport = lambda: _NS(
        rect=lambda: QtCore.QRect(0, 0, 400, 300))
    dialog.image_viewer.mapToScene = lambda p: QtCore.QPointF(1200.0, 800.0)
    point = dialog._default_anchor_scene()
    assert point.x() == pytest.approx(1200.0)
    assert point.y() == pytest.approx(800.0)


def test_default_anchor_falls_back_to_nadir(app, qtbot, isolated_settings):
    """With no usable view centre the overlay opens at the straight-down
    point (compact, upright silhouette at any camera angle)."""
    from core.services.CameraModel import CameraModel

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    dialog.image_viewer.mapToScene = None  # not callable -> raises
    dialog.image_viewer.sceneRect = None   # fallback path raises too
    point = dialog._default_anchor_scene()
    assert point.x() == pytest.approx(5472 / 2.0, abs=1.0)
    assert point.y() == pytest.approx(3078 / 2.0, abs=1.0)


def test_is_near_nadir_gates_on_pitch(app, qtbot, isolated_settings):
    from core.services.CameraModel import CameraModel

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -89.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    assert dialog._is_near_nadir() is True
    dialog.camera = CameraModel(50.0, -45.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    assert dialog._is_near_nadir() is False


def test_recenter_falls_back_to_nadir_without_a_view_center(app, qtbot,
                                                            isolated_settings):
    """When the viewport centre can't be determined at all, Recenter falls
    back to the default nadir placement instead of breaking."""
    from core.services.CameraModel import CameraModel
    from core.views.images.viewer.dialogs.PersonReferenceDialog import (
        _AnchorHandle,
    )

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    dialog.image_viewer.mapToScene = None  # not callable -> raises
    dialog.image_viewer.sceneRect = None   # fallback path raises too
    dialog.anchor_item = _AnchorHandle(dialog)
    dialog.anchor_item.setPos(10.0, 10.0)  # simulate an off-nadir position

    dialog._recenter()

    assert dialog.anchor_item.pos().x() == pytest.approx(5472 / 2.0, abs=1.0)
    assert dialog.anchor_item.pos().y() == pytest.approx(3078 / 2.0, abs=1.0)


def test_recenter_moves_to_current_view_center(app, qtbot, isolated_settings):
    """Recenter pulls the person to where the user is currently looking
    (field request: it used to jump back to the full-image default)."""
    from types import SimpleNamespace as _NS
    from core.services.CameraModel import CameraModel
    from core.views.images.viewer.dialogs.PersonReferenceDialog import (
        _AnchorHandle,
    )

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    # Simulate a zoomed/panned viewer whose viewport centre is (1200, 800).
    dialog.image_viewer.viewport = lambda: _NS(
        rect=lambda: QtCore.QRect(0, 0, 400, 300))
    dialog.image_viewer.mapToScene = lambda p: QtCore.QPointF(1200.0, 800.0)
    dialog.anchor_item = _AnchorHandle(dialog)
    dialog.anchor_item.setPos(10.0, 10.0)

    dialog._recenter()

    assert dialog.anchor_item.pos().x() == pytest.approx(1200.0)
    assert dialog.anchor_item.pos().y() == pytest.approx(800.0)


def test_recenter_clamps_to_image_bounds(app, qtbot, isolated_settings):
    """A viewport centre outside the image cannot fling the person off-frame."""
    from types import SimpleNamespace as _NS
    from core.services.CameraModel import CameraModel
    from core.views.images.viewer.dialogs.PersonReferenceDialog import (
        _AnchorHandle,
    )

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    dialog.image_viewer.viewport = lambda: _NS(
        rect=lambda: QtCore.QRect(0, 0, 400, 300))
    dialog.image_viewer.mapToScene = lambda p: QtCore.QPointF(-500.0, 99999.0)
    dialog.anchor_item = _AnchorHandle(dialog)

    dialog._recenter()

    assert dialog.anchor_item.pos().x() == pytest.approx(0.0)
    assert dialog.anchor_item.pos().y() == pytest.approx(3078.0)


def test_persists_on_change(app, qtbot, isolated_settings):
    dialog = _make_dialog(qtbot)

    dialog.sitting_check.setChecked(True)
    dialog.standing_check.setChecked(False)
    dialog.shadow_check.setChecked(False)
    dialog.size_combo.setCurrentIndex(
        dialog.size_combo.findData('small_child'))

    # A fresh service reads the values back from the temp INI.
    reread = SettingsService()
    assert reread.get_bool_setting(SETTING_SHOW_SITTING) is True
    assert reread.get_bool_setting(SETTING_SHOW_STANDING) is False
    assert reread.get_bool_setting(SETTING_SHOW_SHADOWS) is False
    assert reread.get_setting(SETTING_SIZE_KEY) == 'small_child'


# ---------------------------------------------------------------------------
# Auto-zoom to a sub-visible reference person (high-altitude imagery)
# ---------------------------------------------------------------------------

import numpy as np
from types import SimpleNamespace

from core.views.images.viewer.dialogs.PersonReferenceDialog import (
    MIN_LEGIBLE_SCREEN_PX,
)


class _StubViewer:
    """Viewer stand-in: identity scene->screen mapping, records zooms."""

    def __init__(self):
        self.scene = MagicMock()
        self.zoom_calls = []

    def mapFromScene(self, rect):
        result = MagicMock()
        result.boundingRect.return_value = QtCore.QRect(
            0, 0, int(rect.width()), int(rect.height()))
        return result

    def zoomToRect(self, rect):
        self.zoom_calls.append(QtCore.QRectF(rect))


def _camera_image_service(agl_m, working_agl_m=None, pitch=-90.0):
    """Image service stub yielding a real CameraModel.

    ``agl_m`` is the altitude the image itself reports (height above the
    takeoff point for DJI). ``working_agl_m`` is what the DEM makes of it -
    height above the ground being photographed - and defaults to the same
    figure, i.e. flat ground.
    """
    def working_altitude(use_terrain=True, **_kwargs):
        if use_terrain and working_agl_m is not None:
            return working_agl_m
        return agl_m

    return SimpleNamespace(
        get_camera_intrinsics=lambda: {
            'focal_length_mm': 50.0,
            'sensor_width_mm': 36.0,
            'sensor_height_mm': 24.0,
        },
        get_relative_altitude=lambda unit: agl_m,
        get_working_altitude_m=working_altitude,
        get_camera_pitch=lambda: pitch,
        get_camera_yaw=lambda: 0.0,
        img_array=np.zeros((579, 869, 3), dtype=np.uint8),
    )


def _make_projected_dialog(qtbot, agl_m):
    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(agl_m), 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)
    return dialog, viewer


def test_auto_zooms_when_person_is_sub_visible(app, qtbot, isolated_settings):
    """High-altitude imagery (WALDO-style): the ~1px person gets framed."""
    dialog, viewer = _make_projected_dialog(qtbot, agl_m=1500.0)

    assert dialog.camera is not None
    assert len(viewer.zoom_calls) == 1
    target = viewer.zoom_calls[0]
    # The zoom target frames the silhouette bounds
    bounds = dialog._reference_bounds_scene()
    assert bounds is not None
    assert target.contains(bounds.center())
    assert target.width() >= 80.0


def test_no_auto_zoom_when_person_is_legible(app, qtbot, isolated_settings):
    """Drone-altitude imagery: the person is tens of pixels tall; no zoom."""
    dialog, viewer = _make_projected_dialog(qtbot, agl_m=40.0)

    assert dialog.camera is not None
    bounds = dialog._reference_bounds_scene()
    assert bounds is not None
    assert max(bounds.width(), bounds.height()) >= MIN_LEGIBLE_SCREEN_PX
    assert viewer.zoom_calls == []


def test_auto_zoom_failure_is_non_fatal(app, qtbot, isolated_settings):
    """A viewer without zoom support must not break the overlay."""
    viewer = _StubViewer()
    del viewer.zoom_calls
    viewer.zoomToRect = None  # not callable -> raises inside the guard

    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(1500.0), 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert dialog.camera is not None  # dialog still built the overlay


# ---------------------------------------------------------------------------
# Shadow trace -> time of day (the traced shadow drives the sun rendering)
# ---------------------------------------------------------------------------

import math
from datetime import datetime, timezone

_TRACE_LAT, _TRACE_LON = 36.8, -118.2


def _patch_sun_metadata(monkeypatch, claimed_utc):
    """Make the dialog resolve GPS + capture time without touching disk."""
    import core.views.images.viewer.dialogs.PersonReferenceDialog as dlg_mod
    monkeypatch.setattr(dlg_mod, 'MetaDataHelper', SimpleNamespace(
        get_exif_data_piexif=lambda path: {},
        get_xmp_data=lambda path, parse=True: None))
    monkeypatch.setattr(dlg_mod, 'LocationInfo', SimpleNamespace(
        get_gps=lambda exif_data: {'latitude': _TRACE_LAT,
                                   'longitude': _TRACE_LON}))
    monkeypatch.setattr(
        dlg_mod, 'resolve_capture_utc',
        lambda exif, xmp, lat=None, lon=None: (claimed_utc, 'gps'))


def _solved_trace_dialog(qtbot, monkeypatch, truth, claimed):
    """Dialog with a completed shadow trace built from the real sun at ``truth``."""
    from core.services.shadow.SolarPosition import get_solar_position

    _patch_sun_metadata(monkeypatch, claimed)
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    assert dialog.trace_shadow_button.isEnabled()

    # The camera is nadir with yaw 0, so image +u = east and +v = south.
    # Trace the shadow a real sun at ``truth`` would cast.
    _elev, sun_az = get_solar_position(_TRACE_LAT, _TRACE_LON, truth)
    shadow_rad = math.radians((sun_az + 180.0) % 360.0)
    base = (434.0, 289.0)  # ~image centre = ground nadir
    tip = (base[0] + 100.0 * math.sin(shadow_rad),
           base[1] - 100.0 * math.cos(shadow_rad))

    dialog._trace_active = True
    dialog._on_trace_click(*base)
    assert dialog._trace_override_utc is None  # one click is not enough
    dialog._on_trace_click(*tip)
    return dialog, sun_az


def test_shadow_trace_solves_and_applies_time(app, qtbot, isolated_settings,
                                              monkeypatch):
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)    # 10:00 PDT
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)  # clock wrong
    dialog, sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)

    assert dialog._trace_override_utc is not None
    assert abs((dialog._trace_override_utc - truth).total_seconds()) < 300
    assert dialog.sun_time_source == 'shadow_trace'
    # The rendered sun now matches the traced moment, not the camera clock.
    assert dialog.sun_az == pytest.approx(sun_az, abs=2.0)
    assert dialog.trace_shadow_button.text() == 'Clear traced time'


def test_shadow_trace_clear_restores_clock_time(app, qtbot, isolated_settings,
                                                monkeypatch):
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)
    assert dialog.sun_time_source == 'shadow_trace'

    dialog._on_trace_shadow_clicked()  # "Clear traced time"

    assert dialog._trace_override_utc is None
    assert dialog.sun_time_source == 'gps'
    assert dialog.trace_shadow_button.text() == 'Trace shadow...'
    assert dialog._trace_items == []


def test_shadow_trace_disabled_without_camera(app, qtbot, isolated_settings,
                                              monkeypatch):
    """No camera model (missing metadata) -> the trace button stays off."""
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    _patch_sun_metadata(monkeypatch, claimed)
    dialog = _make_dialog(qtbot)  # null-camera mock
    assert dialog.camera is None
    assert not dialog.trace_shadow_button.isEnabled()


def test_trace_toggles_viewer_point_capture(app, qtbot, isolated_settings,
                                            monkeypatch):
    """Arming the trace must put the image viewer in point-capture mode:
    on the main image the left button region-zooms, so without capture the
    trace clicks never reach the dialog (field-reported bug)."""
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    _patch_sun_metadata(monkeypatch, claimed)
    dialog, viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    calls = []
    viewer.leftMouseButtonPressed = MagicMock()  # connectable stand-in
    viewer.begin_point_capture = lambda owner=None: calls.append(('begin', owner))
    viewer.end_point_capture = lambda owner=None: calls.append(('end', owner))

    dialog._begin_trace()
    assert dialog._trace_active
    # Held as the dialog, so the viewer can tell its clicks from Measure's.
    assert calls == [('begin', dialog)]
    calls[:] = ['begin']

    dialog._end_trace(cancelled=True)
    assert calls == ['begin', ('end', dialog)]

    # Ending again (every image change and the close path do) must not hand
    # back a capture this dialog no longer holds.
    dialog._end_trace(cancelled=True)
    assert calls == ['begin', ('end', dialog)]


@pytest.mark.parametrize('dismiss', ['escape', 'close'])
def test_dismissing_the_dialog_ends_the_trace_capture(app, qtbot, isolated_settings,
                                                      monkeypatch, dismiss):
    """Esc ends a QDialog through reject(), which never reaches closeEvent:
    mid-trace the image kept capturing clicks - in the classic scheme its
    box-zoom button - and the silhouettes stayed in the scene."""
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    _patch_sun_metadata(monkeypatch, claimed)
    dialog, viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    calls = []
    viewer.leftMouseButtonPressed = MagicMock()  # connectable stand-in
    viewer.begin_point_capture = lambda owner=None: calls.append('begin')
    viewer.end_point_capture = lambda owner=None: calls.append('end')
    dialog.show()
    dialog._begin_trace()
    assert calls == ['begin']

    if dismiss == 'escape':
        dialog.reject()
    else:
        dialog.close()

    assert not dialog.isVisible()
    assert not dialog._trace_active
    assert calls[-1] == 'end'
    assert dialog.pose_items == {}, "the overlay is taken off the image"


def test_shadow_trace_reset_on_image_change(app, qtbot, isolated_settings,
                                            monkeypatch):
    """Switching images drops the traced time (it belongs to one frame)."""
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)
    assert dialog._trace_override_utc is not None

    dialog.update_for_image(_camera_image_service(40.0), 'other-image.jpg')
    dialog._apply_pending_image()  # flush the deferred rebuild

    assert dialog._trace_override_utc is None
    assert dialog.sun_time_source == 'gps'
    assert dialog.trace_shadow_button.text() == 'Trace shadow...'


# ---------------------------------------------------------------------------
# Anchor placement avoids the selected AOI (radius + 40 px clearance)
# ---------------------------------------------------------------------------

def _viewer_with_selected_aoi(center, radius, aoi_index=0):
    """Minimal parent-viewer stand-in exposing one selected AOI."""
    return SimpleNamespace(
        aoi_controller=SimpleNamespace(selected_aoi_index=aoi_index),
        images=[{'areas_of_interest': [{'center': center, 'radius': radius}]}],
        current_image=0,
    )


def _dialog_with_view_center(qtbot, view_center):
    from types import SimpleNamespace as _NS
    from core.services.CameraModel import CameraModel

    dialog = _make_dialog(qtbot)
    dialog.camera = CameraModel(50.0, -90.0, 0.0, 8.38, 13.2, 8.8, 5472, 3078)
    dialog.image_viewer.viewport = lambda: _NS(
        rect=lambda: QtCore.QRect(0, 0, 400, 300))
    dialog.image_viewer.mapToScene = lambda p: QtCore.QPointF(*view_center)
    return dialog


def test_anchor_shifts_left_of_a_centered_aoi(app, qtbot, isolated_settings):
    """View centred on the selected AOI: the person lands left of the AOI's
    radius + 40 px, level with it, instead of on top of it."""
    dialog = _dialog_with_view_center(qtbot, (1200.0, 800.0))
    dialog._parent_viewer = _viewer_with_selected_aoi((1200, 800), 30)

    point = dialog._default_anchor_scene()

    assert point.x() == pytest.approx(1200.0 - (30 + 40))
    assert point.y() == pytest.approx(800.0)


def test_anchor_shifts_right_when_left_is_off_image(app, qtbot,
                                                    isolated_settings):
    """An AOI near the left edge pushes the person to its right instead."""
    dialog = _dialog_with_view_center(qtbot, (50.0, 800.0))
    dialog._parent_viewer = _viewer_with_selected_aoi((50, 800), 30)

    point = dialog._default_anchor_scene()

    assert point.x() == pytest.approx(50.0 + (30 + 40))
    assert point.y() == pytest.approx(800.0)


def test_anchor_unmoved_when_view_is_not_on_the_aoi(app, qtbot,
                                                    isolated_settings):
    """A view centred far from the selected AOI keeps its own centre."""
    dialog = _dialog_with_view_center(qtbot, (2000.0, 1500.0))
    dialog._parent_viewer = _viewer_with_selected_aoi((1200, 800), 30)

    point = dialog._default_anchor_scene()

    assert point.x() == pytest.approx(2000.0)
    assert point.y() == pytest.approx(1500.0)


def test_anchor_unmoved_without_a_selected_aoi(app, qtbot, isolated_settings):
    dialog = _dialog_with_view_center(qtbot, (1200.0, 800.0))
    dialog._parent_viewer = _viewer_with_selected_aoi((1200, 800), 30,
                                                      aoi_index=-1)

    point = dialog._default_anchor_scene()

    assert point.x() == pytest.approx(1200.0)
    assert point.y() == pytest.approx(800.0)


# ---------------------------------------------------------------------------
# Image-change rebuilds defer so navigation (gallery zoom-to-AOI) wins
# ---------------------------------------------------------------------------

def test_image_change_rebuilds_immediately(app, qtbot, isolated_settings):
    """The rebuild runs inline, because the caller already arrived at the
    right moment.

    This used to be deferred 300 ms so an in-flight navigation could land
    first. The Viewer now calls in as the load pipeline's final step - after
    the zoom the navigation requested - so there is nothing left to wait
    for, and waiting a fixed 300 ms was only ever right on some machines.
    """
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    assert dialog.anchor_item is not None

    dialog.update_for_image(_camera_image_service(40.0), 'other-image.jpg')

    assert dialog._pending_image is None        # consumed, not queued
    assert dialog.anchor_item is not None       # rebuilt for the new image
    assert dialog.image_path == 'other-image.jpg'


def test_image_change_never_auto_zooms(app, qtbot, isolated_settings):
    """A gallery AOI click zooms the new image to the AOI; the dialog's
    legibility auto-zoom must not stomp it (field report). The auto-zoom
    belongs to the FIRST open only - once the dialog is up, an image
    change is the operator's own navigation and the view stays put."""
    dialog, viewer = _make_projected_dialog(qtbot, agl_m=1500.0)
    assert len(viewer.zoom_calls) == 1  # auto-zoomed once on open

    dialog.update_for_image(_camera_image_service(1500.0), 'other-image.jpg')
    dialog._apply_pending_image()

    assert len(viewer.zoom_calls) == 1  # no second auto-zoom, ever


def test_pending_image_change_dropped_on_close(app, qtbot, isolated_settings):
    """A rebuild must not run into a closed dialog.

    It would re-add overlay items nothing would ever remove. The request is
    still held between the two halves, so closing has to clear it - and a
    stray apply afterwards has to be a no-op.
    """
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    dialog._pending_image = (_camera_image_service(40.0), 'other-image.jpg', None)

    dialog.close()

    assert dialog._pending_image is None
    dialog._apply_pending_image()  # stray fire is a no-op
    assert dialog.anchor_item is None


# ---------------------------------------------------------------------------
# WALDO image set (#9): the same set and scope the folder-open flow uses
# ---------------------------------------------------------------------------

class _WaldoSelf:
    def __init__(self, image_path, viewer):
        self.image_path = image_path
        self._viewer = viewer

    def parent(self):
        return self._viewer


def _waldo_jpeg(path):
    from tests.core.services.waldo.waldo_fixtures import make_jpeg
    path.parent.mkdir(parents=True, exist_ok=True)
    return make_jpeg(path, 39.0, -120.0, 2000.0)


def test_waldo_set_comes_from_the_viewer_across_sortie_folders(tmp_path):
    from types import SimpleNamespace
    from core.views.images.viewer.dialogs.PersonReferenceDialog import PersonReferenceDialog
    a = _waldo_jpeg(tmp_path / "s1" / "0_000_00_001.JPG")
    b = _waldo_jpeg(tmp_path / "s2" / "0_000_00_001.jpg")
    c = _waldo_jpeg(tmp_path / "s2" / "1_000_00_001.jpg")
    viewer = SimpleNamespace(source_images=[{'path': a}, {'path': b}, {'path': c},
                                            {'path': str(tmp_path / "DJI_0001.JPG")}])
    fake = _WaldoSelf(b, viewer)
    assert PersonReferenceDialog._waldo_set_paths(fake) == [a, b, c]
    fake._waldo_set_paths = lambda: PersonReferenceDialog._waldo_set_paths(fake)
    assert PersonReferenceDialog._waldo_folder_paths(fake) == [b, c]


def test_waldo_set_without_a_viewer_lists_any_jpeg_case(tmp_path):
    from core.views.images.viewer.dialogs.PersonReferenceDialog import PersonReferenceDialog
    upper = _waldo_jpeg(tmp_path / "0_000_00_001.JPG")
    lower = _waldo_jpeg(tmp_path / "0_000_00_002.jpg")
    fake = _WaldoSelf(lower, None)
    # The old lowercase '*.jpg' glob missed WALDO's '.JPG' files on
    # case-sensitive file systems.
    assert PersonReferenceDialog._waldo_set_paths(fake) == [upper, lower]


# ---------------------------------------------------------------------------
# Altitude plane: the person is scaled from the viewer's working altitude
# ---------------------------------------------------------------------------

from core.views.images.viewer.dialogs.PersonReferenceDialog import (
    EARTH_RADIUS_M,
    SIZE_CLASSES,
)


class _FakeTerrain:
    """DEM stand-in: a plane rising to the north, recording every lookup."""

    enabled = True

    def __init__(self, base_m=1000.0, rise_per_m_north=0.0):
        self.base_m = base_m
        self.rise_per_m_north = rise_per_m_north
        self.calls = []  # (lat, lon, offline_only)

    def elevation_at_north(self, north_m):
        return self.base_m + self.rise_per_m_north * north_m

    def get_elevation(self, lat, lon, offline_only=False):
        self.calls.append((lat, lon, offline_only))
        north_m = math.radians(lat - _TRACE_LAT) * EARTH_RADIUS_M
        return SimpleNamespace(source='terrain',
                               elevation_m=self.elevation_at_north(north_m))


def _patch_terrain(monkeypatch, terrain):
    monkeypatch.setattr(
        'core.services.image.AOIService._get_terrain_service', lambda: terrain)
    return terrain


def test_person_is_scaled_from_height_above_the_photographed_ground(
        app, qtbot, isolated_settings):
    """100 m above takeoff over ground 40 m higher than takeoff: the person
    is 60 m below the camera, which is what the GSD readout is computed
    with. Scaling from the reported 100 m drew it 40 % too small."""
    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(100.0, working_agl_m=60.0),
        'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert dialog.camera.agl_m == pytest.approx(60.0)


def test_an_asserted_agl_outranks_the_dem(app, qtbot, isolated_settings):
    """The operator override (or a Wingtra per-image AGL) is used as given."""
    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(100.0, working_agl_m=60.0),
        'does-not-exist.jpg', 'ft', agl_override_m=45.0)
    qtbot.addWidget(dialog)

    assert dialog.camera.agl_m == pytest.approx(45.0)


def test_an_override_makes_a_negative_altitude_image_usable(
        app, qtbot, isolated_settings):
    """Negative RelativeAltitude is why the override prompt exists; with the
    override the tool must project instead of reporting missing metadata."""
    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(-12.0), 'does-not-exist.jpg', 'ft',
        agl_override_m=80.0)
    qtbot.addWidget(dialog)

    assert dialog.camera is not None
    assert dialog.camera.agl_m == pytest.approx(80.0)
    assert dialog.status_label.isHidden()


# ---------------------------------------------------------------------------
# The global "use terrain elevation" preference governs the tool
# ---------------------------------------------------------------------------

def test_terrain_preference_off_disables_every_terrain_path(
        app, qtbot, isolated_settings, monkeypatch):
    """With terrain switched off in Preferences the tool uses the reported
    altitude and never consults the DEM - like the rest of the viewer."""
    isolated_settings.set_setting('UseTerrainElevation', False)
    terrain = _patch_terrain(monkeypatch, _FakeTerrain(rise_per_m_north=0.1))
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))

    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(100.0, working_agl_m=60.0),
        'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert dialog.camera.agl_m == pytest.approx(100.0)
    assert dialog.terrain_service is None
    assert dialog._terrain_active() is False
    assert terrain.calls == []
    # The dialog's own checkbox cannot turn it back on, and says why.
    assert dialog.terrain_check.isEnabled() is False
    assert dialog.terrain_check.toolTip() == (
        'Terrain elevation is turned off in Preferences')


def test_terrain_preference_is_read_off_the_viewer(app, qtbot, isolated_settings):
    """The Viewer holds the preference for the session; the dialog follows
    it rather than the stored setting (which still says "on" here)."""
    viewer = _StubViewer()
    service = _camera_image_service(100.0, working_agl_m=60.0)
    dialog = PersonReferenceDialog(None, viewer, service, 'a.jpg', 'ft')
    qtbot.addWidget(dialog)
    assert dialog.camera.agl_m == pytest.approx(60.0)

    dialog._parent_viewer = SimpleNamespace(use_terrain_elevation=False)
    dialog.update_for_image(service, 'b.jpg')
    assert dialog.camera.agl_m == pytest.approx(100.0)

    dialog._parent_viewer = SimpleNamespace(use_terrain_elevation=True)
    dialog.update_for_image(service, 'c.jpg')
    assert dialog.camera.agl_m == pytest.approx(60.0)


def test_terrain_preference_on_enables_the_terrain_checkbox(
        app, qtbot, isolated_settings, monkeypatch):
    _patch_terrain(monkeypatch, _FakeTerrain())
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))

    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)

    assert dialog.terrain_check.isEnabled() is True
    assert dialog._terrain_active() is True


def test_a_preference_change_keeps_the_operators_placement(
        app, qtbot, isolated_settings, monkeypatch):
    """Toggling terrain in Preferences while the tool is open re-resolves
    the camera altitude and the DEM, but it is the same image: the person
    stays where it was dragged and a traced time of day still applies."""
    truth = datetime(2026, 6, 15, 17, 0, tzinfo=timezone.utc)
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    terrain = _patch_terrain(monkeypatch, _FakeTerrain())
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)
    traced = dialog._trace_override_utc
    assert traced is not None

    dialog.anchor_item.setPos(QtCore.QPointF(123.0, 234.0))
    # Same image, now with relief under it: 40 m above takeoff, 30 m above
    # the ground photographed.
    service = _camera_image_service(40.0, working_agl_m=30.0)
    dialog._parent_viewer = SimpleNamespace(use_terrain_elevation=True)
    dialog.apply_terrain_preference(service)
    assert dialog.camera.agl_m == pytest.approx(30.0)
    assert dialog.terrain_service is terrain

    dialog._parent_viewer = SimpleNamespace(use_terrain_elevation=False)
    dialog.apply_terrain_preference(service)

    assert dialog.camera.agl_m == pytest.approx(40.0)
    assert dialog.terrain_service is None
    assert dialog.terrain_check.isEnabled() is False
    assert (dialog.anchor_item.pos().x(), dialog.anchor_item.pos().y()) == (123.0, 234.0)
    assert dialog._trace_override_utc == traced
    assert dialog.sun_time_source == 'shadow_trace'

    dialog._parent_viewer = SimpleNamespace(use_terrain_elevation=True)
    dialog.apply_terrain_preference(service)

    assert dialog.camera.agl_m == pytest.approx(30.0)
    assert dialog.terrain_service is terrain
    assert (dialog.anchor_item.pos().x(), dialog.anchor_item.pos().y()) == (123.0, 234.0)


# ---------------------------------------------------------------------------
# Terrain reference: the ground the camera altitude is measured above
# ---------------------------------------------------------------------------

def test_terrain_reference_is_the_ground_the_camera_is_pointed_at(
        app, qtbot, isolated_settings, monkeypatch):
    """The working altitude is height above the ground at the image centre.

    For a camera tilted forward that is not the ground under the drone, so
    the per-pixel terrain correction has to be referenced to the centre
    point too. Then a person at the image centre stands exactly the working
    altitude below the camera - the figure the GSD readout was computed
    with - and everything else follows from DEM differences.
    """
    terrain = _patch_terrain(monkeypatch, _FakeTerrain(rise_per_m_north=0.1))
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))
    viewer = _StubViewer()
    dialog = PersonReferenceDialog(
        None, viewer, _camera_image_service(60.0, pitch=-60.0),
        'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)
    camera = dialog.camera

    # Camera looks north, 60 deg down: the image centre is ~34.6 m north.
    centre_north = 60.0 / math.tan(math.radians(60.0))
    assert dialog.terrain_ref_elev == pytest.approx(
        terrain.elevation_at_north(centre_north), abs=0.01)
    assert dialog.terrain_ref_elev != pytest.approx(terrain.base_m, abs=1.0)

    centre_foot = dialog._terrain_foot_ned(camera.cx, camera.cy)
    assert centre_foot[2] == pytest.approx(60.0, abs=0.05)

    # The ground under the drone is lower than the centre point by the
    # slope over that distance, so the nadir is further below the camera.
    nadir_u, nadir_v = camera.project(0.0, 0.0, camera.agl_m)
    nadir_foot = dialog._terrain_foot_ned(nadir_u, nadir_v)
    assert nadir_foot[2] == pytest.approx(60.0 + 0.1 * centre_north, abs=0.1)


def test_terrain_reference_under_a_nadir_camera_is_the_ground_below_it(
        app, qtbot, isolated_settings, monkeypatch):
    terrain = _patch_terrain(monkeypatch, _FakeTerrain(rise_per_m_north=0.1))
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))

    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)

    assert dialog.terrain_ref_elev == pytest.approx(terrain.base_m, abs=0.01)


def test_terrain_lookups_never_leave_the_cache(app, qtbot, isolated_settings,
                                               monkeypatch):
    """Every DEM read the dialog makes is offline-only.

    They run on each mouse move while a handle is dragged; a lookup that is
    allowed to fetch a missing tile blocks the UI thread on the network.
    """
    terrain = _patch_terrain(monkeypatch, _FakeTerrain(rise_per_m_north=0.05))
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)

    # Drag the anchor across the image, then rotate: the paths a user hits.
    for x in (100.0, 300.0, 500.0, 700.0):
        dialog.anchor_item.setPos(x, 250.0)
        dialog._on_anchor_moved()
    dialog.rotation_spin.setValue(45)

    assert terrain.calls, "terrain was never consulted"
    assert all(offline_only is True for _lat, _lon, offline_only in terrain.calls)


def test_uncached_terrain_falls_back_to_the_flat_plane(app, qtbot,
                                                       isolated_settings,
                                                       monkeypatch):
    """A tile that is not local yields no terrain; the overlay still draws,
    on the flat plane at the camera altitude."""
    class _ColdCache:
        enabled = True

        def get_elevation(self, lat, lon, offline_only=False):
            assert offline_only is True
            return SimpleNamespace(source='flat', elevation_m=None)

    _patch_terrain(monkeypatch, _ColdCache())
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))

    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)

    assert dialog.terrain_ref_elev is None
    assert dialog.terrain_check.isEnabled() is False
    assert dialog.terrain_check.toolTip() == (
        'Terrain (DEM) data is not available for this image')
    assert dialog._foot_ned()[2] == pytest.approx(40.0)


# ---------------------------------------------------------------------------
# GPS position belongs to one image
# ---------------------------------------------------------------------------

def test_gps_does_not_carry_over_to_an_image_without_it(app, qtbot,
                                                        isolated_settings,
                                                        monkeypatch):
    """An image with no GPS must not have its terrain sampled at the
    previous image's position."""
    import core.views.images.viewer.dialogs.PersonReferenceDialog as dlg_mod

    terrain = _patch_terrain(monkeypatch, _FakeTerrain(rise_per_m_north=0.1))
    _patch_sun_metadata(
        monkeypatch, datetime(2026, 6, 15, 18, 0, tzinfo=timezone.utc))
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    assert dialog.drone_lat == _TRACE_LAT
    assert dialog._terrain_active() is True

    # The next image carries no GPS at all.
    monkeypatch.setattr(dlg_mod, 'LocationInfo', SimpleNamespace(
        get_gps=lambda exif_data: None))
    terrain.calls.clear()
    dialog.update_for_image(_camera_image_service(40.0), 'no-gps.jpg')

    assert dialog.drone_lat is None
    assert dialog.drone_lon is None
    assert terrain.calls == []            # nothing sampled at the stale spot
    assert dialog.terrain_ref_elev is None
    assert dialog._terrain_active() is False
    assert dialog.terrain_check.isEnabled() is False
    assert dialog.trace_shadow_button.isEnabled() is False
    assert dialog.camera is not None      # the person itself still draws


# ---------------------------------------------------------------------------
# Size-class names are extractable, and so translated
# ---------------------------------------------------------------------------

def test_every_size_class_has_a_literal_label(app, qtbot, isolated_settings):
    """The literal in _size_label must match the SIZE_CLASSES source text.

    lupdate only extracts literal tr() arguments, so the names live in two
    places; this keeps them from drifting apart (a size class added to the
    table without a literal would fall back to untranslated English).
    """
    dialog = _make_dialog(qtbot)

    for key, label, _height_in, _weight_lb in SIZE_CLASSES:
        assert dialog._size_label(key) == label
    for index, (key, label, _h, _w) in enumerate(SIZE_CLASSES):
        assert dialog.size_combo.itemData(index) == key
        assert dialog.size_combo.itemText(index).startswith(label)


def test_size_labels_are_not_passed_to_tr_as_variables():
    """self.tr(<variable>) runs fine and extracts nothing - the original
    fault. Every tr() argument in the dialog must be a string literal."""
    import ast
    import inspect
    import core.views.images.viewer.dialogs.PersonReferenceDialog as dlg_mod

    tree = ast.parse(inspect.getsource(dlg_mod))
    offenders = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'tr' and node.args):
            arg = node.args[0]
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                offenders.append(node.lineno)
    assert offenders == []


@pytest.mark.parametrize('language', ['en', 'es', 'it', 'nl'])
def test_size_labels_are_translated_in_every_catalog(language):
    """Each size-class name has a finished entry in each shipped catalog."""
    import os
    import xml.etree.ElementTree as ElementTree

    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))))))))
    catalog = os.path.join(repo_root, 'translations', f'app_{language}.ts')
    root = ElementTree.parse(catalog).getroot()
    context = next(c for c in root.iter('context')
                   if c.findtext('name') == 'PersonReferenceDialog')
    entries = {m.findtext('source'): m.find('translation')
               for m in context.iter('message')}

    for _key, label, _height_in, _weight_lb in SIZE_CLASSES:
        assert label in entries, f"{label!r} missing from app_{language}.ts"
        translation = entries[label]
        assert (translation.text or '').strip(), (
            f"{label!r} has no translation in app_{language}.ts")
        assert translation.get('type') != 'unfinished', (
            f"{label!r} is unfinished in app_{language}.ts")


# ---------------------------------------------------------------------------
# Auto-zoom threshold: ordinary drone imagery keeps the operator's view
# ---------------------------------------------------------------------------

class _ScaledStubViewer(_StubViewer):
    """Stub viewer showing the scene at a fixed fit-zoom scale."""

    def __init__(self, scale):
        super().__init__()
        self.scale = scale

    def mapFromScene(self, rect):
        result = MagicMock()
        result.boundingRect.return_value = QtCore.QRect(
            0, 0, int(round(rect.width() * self.scale)),
            int(round(rect.height() * self.scale)))
        return result


def _mavic_3e_service(agl_m):
    """DJI Mavic 3E wide camera: 5280x3956 on a 17.3x13 mm sensor, 12.29 mm."""
    return SimpleNamespace(
        get_camera_intrinsics=lambda: {
            'focal_length_mm': 12.29,
            'sensor_width_mm': 17.3,
            'sensor_height_mm': 13.0,
        },
        get_relative_altitude=lambda unit: agl_m,
        get_working_altitude_m=lambda use_terrain=True, **_kw: agl_m,
        get_camera_pitch=lambda: -90.0,
        get_camera_yaw=lambda: 0.0,
        img_array=np.zeros((3956, 5280, 3), dtype=np.uint8),
    )


@pytest.mark.parametrize('agl_m', [40.0, 80.0, 120.0])
def test_no_auto_zoom_on_ordinary_drone_imagery(app, qtbot, isolated_settings,
                                                agl_m):
    """A 5280 px frame fitted to a 1500 px viewer draws a person 15-45
    screen px long at drone altitudes: visible, so the view is left alone."""
    viewer = _ScaledStubViewer(scale=1500.0 / 5280.0)
    dialog = PersonReferenceDialog(
        None, viewer, _mavic_3e_service(agl_m), 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert dialog.camera is not None
    assert viewer.zoom_calls == []
    assert dialog.status_label.isHidden()


def test_auto_zoom_does_not_depend_on_which_poses_are_ticked(
        app, qtbot, isolated_settings):
    """Near nadir a standing person is drawn as a shoulder-wide footprint.
    With only that pose ticked the old test measured the footprint and
    zoomed on imagery where the person was perfectly visible."""
    isolated_settings.set_setting(SETTING_SHOW_RECUMBENT, False)
    isolated_settings.set_setting(SETTING_SHOW_SITTING, False)
    viewer = _ScaledStubViewer(scale=1500.0 / 5280.0)
    dialog = PersonReferenceDialog(
        None, viewer, _mavic_3e_service(80.0), 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert dialog.standing_check.isChecked()
    assert not dialog.recumbent_check.isChecked()
    assert viewer.zoom_calls == []


def test_auto_zoom_still_frames_a_sub_visible_person(app, qtbot,
                                                     isolated_settings):
    """High-altitude imagery: a person 2-3 screen px long is framed, with
    the view spanning about ten person-lengths around it."""
    viewer = _ScaledStubViewer(scale=1500.0 / 5280.0)
    dialog = PersonReferenceDialog(
        None, viewer, _mavic_3e_service(1500.0), 'does-not-exist.jpg', 'ft')
    qtbot.addWidget(dialog)

    assert len(viewer.zoom_calls) == 1
    target = viewer.zoom_calls[0]
    length = dialog._person_length_scene()
    assert target.width() == pytest.approx(max(length * 10, 80.0))
    assert target.contains(dialog.anchor_item.pos())
    assert not dialog.status_label.isHidden()


def test_person_length_is_the_selected_height_on_the_ground(app, qtbot,
                                                            isolated_settings):
    """The legibility measure is the person's own length: height / GSD."""
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    gsd_m = 40.0 * 36.0 / (50.0 * 869)   # stub lens: 50 mm on 36 mm, 869 px
    height_m = dialog._selected_height_cm() / 100.0

    assert dialog._person_length_scene() == pytest.approx(height_m / gsd_m,
                                                          rel=1e-3)


# ---------------------------------------------------------------------------
# Shadow trace: both readings of the traced line
# ---------------------------------------------------------------------------

def test_reversed_summer_trace_offers_the_other_reading(app, qtbot,
                                                        isolated_settings,
                                                        monkeypatch):
    """A summer-morning shadow traced tip-first is a valid evening shadow.

    The dialog can no longer present that evening time as *the* answer: it
    names the other reading and offers a one-click swap, which lands on the
    true morning time.
    """
    from core.services.shadow.SolarPosition import get_solar_position

    truth = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)    # 08:00 PDT
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    _patch_sun_metadata(monkeypatch, claimed)
    dialog, _viewer = _make_projected_dialog(qtbot, agl_m=40.0)
    assert dialog.trace_swap_button.isHidden()

    _elev, sun_az = get_solar_position(_TRACE_LAT, _TRACE_LON, truth)
    shadow_rad = math.radians((sun_az + 180.0) % 360.0)
    base = (434.0, 289.0)
    tip = (base[0] + 100.0 * math.sin(shadow_rad),
           base[1] - 100.0 * math.cos(shadow_rad))
    dialog._trace_active = True
    dialog._on_trace_click(*tip)     # tip first: the mistake
    dialog._on_trace_click(*base)

    # As traced it solves as the evening - and says there is another reading.
    assert abs((dialog._trace_override_utc - truth).total_seconds()) > 6 * 3600
    assert not dialog.trace_swap_button.isHidden()
    assert 'Swap direction' in dialog.status_label.text()
    assert 'opposite direction' in dialog.status_label.text()

    dialog.trace_swap_button.click()

    assert abs((dialog._trace_override_utc - truth).total_seconds()) < 300
    assert dialog.sun_az == pytest.approx(sun_az, abs=2.0)
    assert 'tip-to-base' in dialog.status_label.text()
    assert not dialog.trace_swap_button.isHidden()   # can swap back

    dialog.trace_swap_button.click()
    assert abs((dialog._trace_override_utc - truth).total_seconds()) > 6 * 3600


def test_unambiguous_trace_shows_no_swap(app, qtbot, isolated_settings,
                                         monkeypatch):
    """Near midday only one reading fits the sun; nothing to swap to."""
    truth = datetime(2026, 6, 15, 19, 50, tzinfo=timezone.utc)   # ~solar noon
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)

    assert dialog._trace_override_utc is not None
    assert dialog.trace_swap_button.isHidden()
    assert 'Swap direction' not in dialog.status_label.text()


def test_swap_is_withdrawn_when_the_trace_is_cleared(app, qtbot,
                                                     isolated_settings,
                                                     monkeypatch):
    truth = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)
    assert not dialog.trace_swap_button.isHidden()

    dialog._on_trace_shadow_clicked()   # "Clear traced time"

    assert dialog.trace_swap_button.isHidden()
    assert dialog._trace_solution is None and dialog._trace_alternate is None
    dialog._on_trace_swap_clicked()     # a stray click is a no-op
    assert dialog._trace_override_utc is None


def test_swap_is_withdrawn_on_image_change(app, qtbot, isolated_settings,
                                           monkeypatch):
    truth = datetime(2026, 6, 15, 15, 0, tzinfo=timezone.utc)
    claimed = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    dialog, _sun_az = _solved_trace_dialog(qtbot, monkeypatch, truth, claimed)
    assert not dialog.trace_swap_button.isHidden()

    dialog.update_for_image(_camera_image_service(40.0), 'other-image.jpg')

    assert dialog.trace_swap_button.isHidden()
    assert dialog._trace_override_utc is None
