"""GPSMapController: what it tells the open map, and what it does when the
map closes or a canopy build is still running."""

import os
import threading
import types
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import piexif
import pytest
import shiboken6
from PySide6.QtWidgets import QApplication, QMessageBox

from core.controllers.images.viewer.GPSMapController import GPSMapController
from core.controllers.images.viewer.Viewer import Viewer
from core.views.images.viewer.widgets.GPSMapView import GPSMapView
from helpers.MetaDataHelper import MetaDataHelper

LAT0, LON0 = 39.5, -120.2


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class _Settings:
    """A settings store that remembers what it is given."""

    def __init__(self, **values):
        self.values = dict(values)

    def get_bool_setting(self, name, default=False):
        return bool(self.values.get(name, default))

    def get_setting(self, name, default=None):
        return self.values.get(name, default)

    def set_setting(self, name, value):
        self.values[name] = value


class _Dialog:
    """Stands in for GPSMapDialog and records what the controller tells it."""

    def __init__(self, view=None, visible=True):
        self.map_view = view
        self.visible = visible
        self.calls = []

    def isVisible(self):
        return self.visible

    def set_current_image(self, index):
        self.calls.append(('set_current_image', index))

    def update_aoi_marker(self, *args):
        self.calls.append(('update_aoi_marker',) + args)

    def set_offline_mode(self, offline):
        self.calls.append(('set_offline_mode', offline))


def _controller(**parent_attrs):
    parent = types.SimpleNamespace(
        status_controller=MagicMock(), images=[], current_image=0, **parent_attrs)
    return GPSMapController(parent)


# ---------------------------------------------------------------------------
# Current image
# ---------------------------------------------------------------------------

def test_image_without_gps_clears_the_map_highlight(app):
    """The map used to go on highlighting, and drawing the FOV of, the image before it."""
    ctrl = _controller()
    ctrl.map_dialog = _Dialog()
    ctrl.gps_data = [{'index': 0, 'latitude': LAT0, 'longitude': LON0},
                     {'index': 2, 'latitude': LAT0, 'longitude': LON0}]

    ctrl.update_current_image(1)            # image 1 has no GPS: it is not on the map

    assert ('set_current_image', None) in ctrl.map_dialog.calls


def test_image_with_gps_is_highlighted_by_its_map_index(app):
    ctrl = _controller()
    ctrl.map_dialog = _Dialog()
    ctrl.gps_data = [{'index': 0, 'latitude': LAT0, 'longitude': LON0},
                     {'index': 2, 'latitude': LAT0, 'longitude': LON0}]
    ctrl.update_current_image(2)
    assert ('set_current_image', 1) in ctrl.map_dialog.calls


def test_hidden_map_is_not_updated(app):
    ctrl = _controller()
    ctrl.map_dialog = _Dialog(visible=False)
    ctrl.gps_data = [{'index': 0, 'latitude': LAT0, 'longitude': LON0}]
    ctrl.update_current_image(0)
    assert ctrl.map_dialog.calls == []


# ---------------------------------------------------------------------------
# Offline Only
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("offline", [True, False])
def test_offline_preference_is_pushed_to_an_open_map(app, offline):
    ctrl = _controller(settings_service=_Settings(OfflineOnly=offline))
    ctrl.map_dialog = _Dialog()
    ctrl.apply_offline_mode()
    assert ctrl.map_dialog.calls == [('set_offline_mode', offline)]


def test_offline_push_without_a_map_is_harmless(app):
    _controller(settings_service=_Settings(OfflineOnly=True)).apply_offline_mode()


def test_viewer_forwards_the_offline_preference_to_its_map_controller(app):
    viewer = types.SimpleNamespace(gps_map_controller=MagicMock())
    Viewer.apply_offline_only(viewer)
    viewer.gps_map_controller.apply_offline_mode.assert_called_once_with()
    Viewer.apply_offline_only(types.SimpleNamespace())      # no map controller yet


# ---------------------------------------------------------------------------
# Right-click
# ---------------------------------------------------------------------------

def _clickable(mode):
    result = types.SimpleNamespace(
        sample=lambda lat, lon: {'pod': 0.4, 'looks': 2, 'limiting_factor': 0, 'frames': []})
    cache = types.SimpleNamespace(has_result=lambda: True, get_result=lambda: result)
    ctrl = _controller(pod_result_cache=cache)
    shown = []
    ctrl._show_pod_inspect_menu = lambda sample, lat, lon: shown.append('pod_menu')
    ctrl._reverse_locate = lambda lat, lon: shown.append('reverse_locate')
    ctrl._pod_overlay_enabled = True
    ctrl._pod_overlay_mode = mode
    return ctrl, shown


def test_right_click_on_the_canopy_layer_is_a_reverse_lookup(app):
    """It used to open the POD cell menu for a layer that is not POD data."""
    ctrl, shown = _clickable('canopy')
    ctrl.on_map_gps_clicked(LAT0, LON0)
    assert shown == ['reverse_locate']


@pytest.mark.parametrize("mode", ['pod', 'looks'])
def test_right_click_on_a_coverage_layer_opens_the_cell_menu(app, mode):
    ctrl, shown = _clickable(mode)
    ctrl.on_map_gps_clicked(LAT0, LON0)
    assert shown == ['pod_menu']


# ---------------------------------------------------------------------------
# "Download Canopy Data?" prompt
# ---------------------------------------------------------------------------

def _prompting_controller(settings):
    ctrl = _controller(settings_service=settings)
    ctrl.map_dialog = MagicMock()
    ctrl._canopy_service = lambda: None
    ctrl.on_canopy_download_requested = MagicMock()
    return ctrl


def test_dont_ask_again_is_remembered_across_viewer_sessions(app):
    """The offer came back in every new viewer window, with no way to stop it."""
    settings = _Settings()
    first = _prompting_controller(settings)
    first._ask_canopy_download = MagicMock(return_value=(False, True))
    first._maybe_prompt_canopy_download()
    assert settings.values[GPSMapController.CANOPY_PROMPT_DISABLED_SETTING] is True
    first.on_canopy_download_requested.assert_not_called()

    later = _prompting_controller(settings)         # a new viewer window, same settings
    later._ask_canopy_download = MagicMock(return_value=(True, False))
    later._maybe_prompt_canopy_download()
    later._ask_canopy_download.assert_not_called()
    later.on_canopy_download_requested.assert_not_called()


def test_yes_with_dont_ask_again_downloads_and_remembers(app):
    settings = _Settings()
    ctrl = _prompting_controller(settings)
    ctrl._ask_canopy_download = MagicMock(return_value=(True, True))
    ctrl._maybe_prompt_canopy_download()
    ctrl.on_canopy_download_requested.assert_called_once_with()
    assert settings.values[GPSMapController.CANOPY_PROMPT_DISABLED_SETTING] is True


def test_without_dont_ask_again_the_offer_returns_next_session(app):
    settings = _Settings()
    first = _prompting_controller(settings)
    first._ask_canopy_download = MagicMock(return_value=(False, False))
    first._maybe_prompt_canopy_download()
    assert GPSMapController.CANOPY_PROMPT_DISABLED_SETTING not in settings.values

    later = _prompting_controller(settings)
    later._ask_canopy_download = MagicMock(return_value=(False, False))
    later._maybe_prompt_canopy_download()
    later._ask_canopy_download.assert_called_once_with()


def test_the_question_reports_the_checkbox(app):
    ctrl = _controller()

    def tick_and_answer_yes(box):
        box.checkBox().setChecked(True)
        return QMessageBox.StandardButton.Yes

    with patch.object(QMessageBox, 'exec', tick_and_answer_yes):
        assert ctrl._ask_canopy_download() == (True, True)


# ---------------------------------------------------------------------------
# Canopy build: closing, source changes, opacity
# ---------------------------------------------------------------------------

class _SlowCanopy:
    """A canopy source whose read blocks until the test lets it finish."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.sampling = False
        self.closed = False
        self.closed_while_sampling = False

    def sample_grid_spec(self, spec):
        self.sampling = True
        self.started.set()
        self.release.wait(10)
        self.sampling = False
        return None

    def close(self):
        self.closed = True
        if self.sampling:
            self.closed_while_sampling = True


_SPEC = types.SimpleNamespace(crs='EPSG:3857', transform=(2.0, 0.0, -13380000.0, 0.0, -2.0, 4790000.0),
                              width=8, height=8)


def _building_controller(canopy):
    ctrl = _controller()
    ctrl.map_dialog = _Dialog(view=MagicMock())
    ctrl._canopy_svc = canopy
    ctrl._canopy_svc_loaded = True
    ctrl._canopy_service = lambda: ctrl._canopy_svc
    ctrl._canopy_extent_spec = lambda: _SPEC
    ctrl._pod_overlay_enabled = True
    ctrl._pod_overlay_mode = 'canopy'
    return ctrl


def test_closing_the_map_during_a_canopy_build_neither_waits_nor_crashes(app, qtbot):
    """Closing blocked the GUI for 2 s, then dropped a running QThread - which
    aborts the process - and closed the datasets under the reader."""
    canopy = _SlowCanopy()
    ctrl = _building_controller(canopy)
    ctrl._start_canopy_overlay_build(70)
    assert canopy.started.wait(5)
    worker = ctrl._canopy_worker
    assert worker.isRunning()

    ctrl.on_map_dialog_closed()                 # the read is still blocked: this must not wait for it

    assert worker.isRunning()
    assert ctrl._canopy_worker is None
    assert ctrl._canopy_svc is None
    assert not canopy.closed, "datasets closed while the worker was still reading them"

    canopy.release.set()                        # the read finishes on its own
    qtbot.waitUntil(lambda: canopy.closed, timeout=10000)
    assert not canopy.closed_while_sampling
    # ...and the parked thread is released once it has stopped
    qtbot.waitUntil(lambda: not shiboken6.isValid(worker), timeout=10000)
    # The abandoned build's result never reaches the map: no overlay, and no
    # "No canopy data covers this area" for a map that is already closed
    ctrl.map_dialog.map_view.set_pod_overlay.assert_not_called()
    ctrl.map_dialog.map_view.clear_pod_overlay.assert_not_called()
    toasts = [call.args[0] for call in ctrl.parent.status_controller.show_toast.call_args_list]
    assert toasts == ["Building canopy overlay..."]


_QUIT_DURING_BUILD = r"""
import os, sys, time, types
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from core.controllers.images.viewer.GPSMapController import GPSMapController

app = QApplication([])


class SlowCanopy:
    def sample_grid_spec(self, spec):
        time.sleep(1.5)                      # a canopy read still in flight when the app quits
        return None

    def close(self):
        pass


parent = types.SimpleNamespace(
    status_controller=types.SimpleNamespace(show_toast=lambda *a, **k: None), images=[], current_image=0)
ctrl = GPSMapController(parent)
canopy = SlowCanopy()
ctrl._canopy_svc = canopy
ctrl._canopy_service = lambda: canopy
ctrl._canopy_extent_spec = lambda: types.SimpleNamespace(
    crs='EPSG:3857', transform=(2.0, 0, 0, 0, -2.0, 0), width=8, height=8)
ctrl._pod_overlay_enabled = True
ctrl._pod_overlay_mode = 'canopy'
ctrl._start_canopy_overlay_build(70)
assert ctrl._canopy_worker.isRunning()
ctrl.on_map_dialog_closed()                  # the map is closed mid-build...
QTimer.singleShot(0, app.quit)               # ...and the application is quit straight away
app.exec()
print("exited cleanly")
"""


def test_quitting_the_app_during_an_abandoned_canopy_build_does_not_abort(tmp_path):
    """In a child process: the abort would otherwise take pytest down with it."""
    import subprocess
    import sys
    script = tmp_path / "quit_during_build.py"
    script.write_text(_QUIT_DURING_BUILD, encoding="utf-8")
    app_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))))
    env = dict(os.environ, PYTHONPATH=app_root, QT_QPA_PLATFORM="offscreen")

    result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                            env=env, timeout=120)

    assert result.returncode == 0, result.stderr[-2000:]
    assert "exited cleanly" in result.stdout
    assert "Destroyed while thread" not in result.stderr


def test_changing_the_canopy_source_during_a_build_parks_the_old_reader(app, qtbot):
    canopy = _SlowCanopy()
    ctrl = _building_controller(canopy)
    ctrl._start_canopy_overlay_build(70)
    assert canopy.started.wait(5)

    ctrl._close_canopy_service()                # what a source change / re-download does

    assert not canopy.closed
    canopy.release.set()
    qtbot.waitUntil(lambda: canopy.closed, timeout=10000)
    assert not canopy.closed_while_sampling


def test_closing_with_no_build_running_closes_the_datasets_at_once(app):
    canopy = _SlowCanopy()
    ctrl = _building_controller(canopy)
    ctrl.on_map_dialog_closed()
    assert canopy.closed and ctrl._canopy_svc is None


def test_a_finished_build_is_delivered_and_its_thread_released(app, qtbot):
    class _Canopy:
        def sample_grid_spec(self, spec):
            return types.SimpleNamespace(chm=np.full((spec.height, spec.width), 12.0, dtype=np.float32))

        def close(self):
            pass

    ctrl = _building_controller(_Canopy())
    view = ctrl.map_dialog.map_view
    ctrl._start_canopy_overlay_build(70)
    qtbot.waitUntil(lambda: view.set_pod_overlay.called, timeout=10000)
    assert ctrl._canopy_worker is None


def test_opacity_changed_during_a_canopy_build_is_kept(app, qtbot, tmp_path):
    """The overlay used to appear at the opacity captured when the build started."""
    view = GPSMapView(offline_only=True)
    view.tile_loader.cache_dir = tmp_path
    qtbot.addWidget(view)
    ctrl = _controller()
    ctrl.map_dialog = _Dialog(view=view)
    canopy = _SlowCanopy()
    ctrl._canopy_svc = canopy
    ctrl._canopy_service = lambda: canopy
    ctrl._canopy_extent_spec = lambda: _SPEC

    with patch('core.controllers.images.viewer.GPSMapController._CanopyOverlayWorker.start',
               lambda self: None):                       # the build is "running"
        ctrl.on_pod_display_changed(True, 'canopy', 70)
    assert view._pod_opacity == pytest.approx(0.70)      # the requested opacity reaches the view at once

    view.set_pod_overlay_opacity(0.20)                   # the user drags the slider while it builds
    ctrl._canopy_worker = None
    ctrl._on_canopy_overlay_built(np.zeros((8, 8, 4), dtype=np.uint8), _SPEC)

    assert view.pod_overlay_item.opacity() == pytest.approx(0.20)


# ---------------------------------------------------------------------------
# EXIF is read once per file, not once per flag
# ---------------------------------------------------------------------------

def _jpeg_with_gps(path, lat_deg=39, lon_deg=120):
    image = np.random.default_rng(0).integers(0, 255, (48, 64, 3), dtype=np.uint8)
    cv2.imwrite(str(path), image)
    gps = {piexif.GPSIFD.GPSLatitudeRef: b'N', piexif.GPSIFD.GPSLatitude: ((lat_deg, 1), (30, 1), (0, 1)),
           piexif.GPSIFD.GPSLongitudeRef: b'W', piexif.GPSIFD.GPSLongitude: ((lon_deg, 1), (12, 1), (0, 1))}
    piexif.insert(piexif.dump({"GPS": gps}), str(path))


@pytest.fixture
def mission(tmp_path, monkeypatch):
    """Three source images (two with AOIs) and a count of EXIF reads."""
    paths = []
    for i in range(3):
        path = tmp_path / f"IMG_{i}.JPG"
        _jpeg_with_gps(path)
        paths.append(str(path))
    images = [
        {'path': paths[0], 'name': 'IMG_0.JPG', 'areas_of_interest': [{'flagged': False}]},
        {'path': paths[1], 'name': 'IMG_1.JPG', 'areas_of_interest': [{'flagged': False}]},
    ]
    source_images = [{'path': p, 'name': os.path.basename(p)} for p in paths]
    reads = []
    real_read = MetaDataHelper.get_exif_data_piexif

    def counting_read(path):
        reads.append(path)
        return real_read(path)

    monkeypatch.setattr(MetaDataHelper, 'get_exif_data_piexif', staticmethod(counting_read))
    ctrl = _controller()
    ctrl.parent.images = images
    ctrl.parent.source_images = source_images
    return ctrl, images, paths, reads


def test_flag_refresh_with_the_map_open_reads_no_files(app, mission):
    """Every flag toggle used to re-read the EXIF of every source image."""
    ctrl, images, paths, reads = mission
    ctrl.extract_gps_data()                         # opening the map
    assert sorted(reads) == sorted(paths)
    assert len(ctrl.gps_data) == 3
    reads.clear()

    ctrl.map_dialog = _Dialog(visible=True)
    images[1]['areas_of_interest'][0]['flagged'] = True
    with patch('os.stat', side_effect=AssertionError("the open map must not touch the files")):
        ctrl.extract_gps_data()                     # what a flag toggle triggers

    assert reads == []
    flagged = {entry['name']: entry['has_flagged'] for entry in ctrl.gps_data}
    assert flagged == {'IMG_0.JPG': False, 'IMG_1.JPG': True, 'IMG_2.JPG': False}
    assert [entry['is_source_only'] for entry in ctrl.gps_data].count(True) == 1


def test_reopening_the_map_rereads_only_changed_files(app, mission):
    ctrl, images, paths, reads = mission
    ctrl.extract_gps_data()
    reads.clear()

    ctrl.extract_gps_data()                         # reopened: nothing changed on disk
    assert reads == []

    _jpeg_with_gps(paths[2], lat_deg=40)            # one file was rewritten
    stat = os.stat(paths[2])
    os.utime(paths[2], ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    ctrl.extract_gps_data()
    assert reads == [paths[2]]
    moved = next(entry for entry in ctrl.gps_data if entry['image_path'] == paths[2])
    assert moved['latitude'] == pytest.approx(40.5)


def test_images_without_gps_are_remembered_as_such(app, mission, tmp_path):
    ctrl, images, paths, reads = mission
    bare = tmp_path / "NOGPS.JPG"
    cv2.imwrite(str(bare), np.zeros((8, 8, 3), dtype=np.uint8))
    ctrl.parent.source_images.append({'path': str(bare), 'name': 'NOGPS.JPG'})
    ctrl.extract_gps_data()
    assert len(ctrl.gps_data) == 3
    reads.clear()
    ctrl.extract_gps_data()
    assert reads == []


def test_rewritten_files_are_read_again_even_with_the_map_open(app, mission):
    """A WALDO restamp rewrites the files; the map must not go on trusting old reads."""
    ctrl, images, paths, reads = mission
    ctrl.extract_gps_data()
    view = MagicMock()
    ctrl.map_dialog = _Dialog(view=view, visible=True)
    reads.clear()

    ctrl.invalidate_image_metadata()
    view.invalidate_image_metadata.assert_called_once_with()
    ctrl.extract_gps_data()

    assert sorted(reads) == sorted(paths)


def test_waldo_restamp_invalidates_the_map(app):
    from core.controllers.images.viewer.WaldoPrePassController import invalidate_attitude_caches
    viewer = types.SimpleNamespace(gps_map_controller=MagicMock())
    invalidate_attitude_caches(viewer)
    viewer.gps_map_controller.invalidate_image_metadata.assert_called_once_with()
    # a viewer whose map controller predates the hook is left alone
    invalidate_attitude_caches(types.SimpleNamespace(gps_map_controller=object()))
