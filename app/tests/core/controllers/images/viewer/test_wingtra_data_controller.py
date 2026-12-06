"""WingtraDataController - the operator's side of Wingtra geotags.

Reading, matching and the AGL arithmetic are covered against the service in
app/tests/core/services/image/test_wingtra_data_service.py. What matters here
is the operator's flow: what is offered and when, what a load, a reload and a
removal leave in the viewer's image dicts, and what is persisted in
ADIAT_Data.xml.
"""

import importlib
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox, QWidget

from core.controllers.images.viewer.WingtraDataController import (
    ACTION_LOAD_ANOTHER,
    ACTION_REMOVE,
    AglTerrainWorker,
    WingtraDataController,
)
from core.services.XmlService import XmlService
from core.services.image.WingtraDataService import (
    AGL_CANCELLED,
    AGL_NO_GEOID,
    AGL_NO_TERRAIN,
    AGL_TERRAIN_DISABLED,
    GEOTAG_PITCH_KEY,
    GEOTAG_ROLL_KEY,
    GEOTAGS_DECLINED,
    GEOTAGS_LOADED,
    METERS_TO_FEET,
    WingtraCsvCandidate,
    WingtraImageData,
    kappa_to_bearing,
    opk_to_camera_pose,
)

MODULE = importlib.import_module('core.controllers.images.viewer.WingtraDataController')

WINGTRA_HEADER = (
    "# image name,latitude [decimal degrees],longitude [decimal degrees],"
    "altitude [meter],omega [degrees],phi [degrees],kappa [degrees],"
    "accuracy horizontal [meter],accuracy vertical [meter]"
)


class _Settings:
    """Enough of SettingsService for the controller."""

    def __init__(self, **values):
        self.values = dict(values)

    def get_setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value

    def get_bool_setting(self, key, default=False):
        return bool(self.values.get(key, default))


class _Recorder:
    def __init__(self):
        self.calls = []

    def show_toast(self, text, msec, color=None):
        self.calls.append(text)

    def load_image(self):
        self.calls.append('load_image')

    def invalidate_aoi_service_cache(self):
        self.calls.append('invalidate')


class _Viewer(QWidget):
    """A real widget, so dialogs can parent to it, with the viewer's
    attributes the controller reads."""

    def __init__(self, folder, *names):
        super().__init__()
        self.images = [{'name': name, 'path': str(folder / name)} for name in names]
        self.source_images = []
        self.settings_service = _Settings(UseTerrainElevation=True)
        self.status_controller = _Recorder()
        self.image_load_controller = _Recorder()
        self.aoi_controller = _Recorder()
        xml_path = folder / "ADIAT_Data.xml"
        if not xml_path.exists():
            xml_path.write_text("<data><images/></data>")
        self.xml_path = str(xml_path)
        self.xml_service = XmlService(self.xml_path)
        # The real shared save path, as Viewer.save_results wires it.
        from core.controllers.images.viewer.ResultsSaveController import ResultsSaveController
        self.save_results = ResultsSaveController(self).save


@pytest.fixture
def viewer(qtbot, tmp_path):
    def make(*names, folder=None):
        widget = _Viewer(folder or tmp_path, *names)
        qtbot.addWidget(widget)
        return widget
    return make


@pytest.fixture(autouse=True)
def no_terrain(monkeypatch):
    """No elevation source unless a test sets one: a load then has nothing
    to download, and no test reaches the network."""
    monkeypatch.setattr('core.services.image.WingtraDataService.get_terrain_service',
                        lambda logger=None: None)


class _WorkerTerrain:
    """The worker's own TerrainService: records where it was asked, and on
    which thread, and whether it was built with the geoid. What it is asked
    online is "downloaded" into ``downloaded``, shared by every instance;
    with ``remember``, cache-only reads answer from it."""

    built = []
    gate = None
    downloaded = set()
    remember = False

    def __init__(self, enable_geoid=True, **kwargs):
        self.enable_geoid = enable_geoid
        self.thread = threading.get_ident()
        self.points = []
        self.closed = False
        type(self).built.append(self)

    def get_elevation(self, lat, lon, offline_only=False):
        gate = type(self).gate
        if gate is not None:
            gate.wait(5)
        self.points.append((lat, lon, offline_only))
        if offline_only and not (type(self).remember and (lat, lon) in type(self).downloaded):
            return SimpleNamespace(source='none', elevation_m=None)
        type(self).downloaded.add((lat, lon))
        return SimpleNamespace(source='terrain', elevation_m=100.0)

    def close(self):
        self.closed = True


@pytest.fixture
def worker_terrain(monkeypatch):
    _WorkerTerrain.built = []
    _WorkerTerrain.gate = None
    _WorkerTerrain.downloaded = set()
    _WorkerTerrain.remember = False
    monkeypatch.setattr('core.services.terrain.TerrainService', _WorkerTerrain)
    return _WorkerTerrain


class _ElevationBySource:
    """The UI thread's shared terrain service: a fixed elevation, or no
    terrain at all. The AGL arithmetic reads it cache-only."""

    enabled = True
    offline_only = False

    def __init__(self, elevation_m):
        self.elevation_m = elevation_m
        self.reads = []

    def get_elevation(self, lat, lon, offline_only=False):
        self.reads.append(offline_only)
        if self.elevation_m is None:
            return SimpleNamespace(elevation_m=None, geoid_undulation_m=None, source='flat')
        return SimpleNamespace(elevation_m=self.elevation_m, geoid_undulation_m=0.0, source='terrain')


def _shared_terrain(monkeypatch, terrain):
    monkeypatch.setattr('core.services.image.WingtraDataService.get_terrain_service',
                        lambda logger=None: terrain)
    return terrain


class _AglCalls(list):
    """``(row count, use_terrain)`` per compute_agl call; ``details`` keeps
    the keywords and the calling thread. ``warm`` is what the DEM cache
    held before the load."""

    def __init__(self):
        super().__init__()
        self.details = []
        self.warm = set()


_UI_TERRAIN = _ElevationBySource(0.0)


@pytest.fixture
def flat_agl(monkeypatch, worker_terrain):
    """A 100 m AGL for every row whose ground is in the DEM cache: ``warm``,
    or downloaded by the worker. Like compute_agl, it reads the cache only."""
    seen = _AglCalls()

    def fake(rows, **kwargs):
        rows = list(rows)
        use_terrain = kwargs.get('use_terrain', True)
        seen.append((len(rows), use_terrain))
        seen.details.append(dict(kwargs, thread=threading.current_thread()))
        cached = seen.warm | worker_terrain.downloaded
        computed = 0
        for row in rows:
            if not use_terrain:
                row.altitude_agl, row.agl_issue = None, AGL_TERRAIN_DISABLED
            elif (row.latitude, row.longitude) in cached:
                row.altitude_agl, row.agl_issue = 100.0, None
                computed += 1
            else:
                row.altitude_agl, row.agl_issue = None, AGL_NO_TERRAIN
        return computed

    monkeypatch.setattr(MODULE, 'compute_agl', fake)
    _shared_terrain(monkeypatch, _UI_TERRAIN)
    return seen


def _write_geotags(folder, *names, file_name="Flight 1 geotags.csv", kappa=90.0, omega=0.0, phi=0.0,
                   points=None):
    def row(name):
        lat, lon = (points or {}).get(name, (43.78, -110.72))
        return f"{name},{lat},{lon},2190.0,{omega},{phi},{kappa},5.00,10.00"

    rows = [row(name) for name in names]
    path = folder / file_name
    path.write_text("\n".join([WINGTRA_HEADER, *rows]) + "\n", encoding="utf-8")
    return str(path)


def _saved_link(viewer):
    return XmlService(viewer.xml_path).get_wingtra_geotags()


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------

def test_a_load_writes_pose_and_agl_into_the_image_dicts(viewer, tmp_path, flat_agl):
    """Every consumer - rotation, the GPS map, exports, coverage - reads
    image['bearing'] / ImageService.pose_kwargs / wingtra_agl_ft."""
    v = viewer("A.JPG", "B.JPG")
    csv_path = _write_geotags(tmp_path, "A.JPG", kappa=90.0, omega=2.0, phi=-1.0)
    controller = WingtraDataController(v)

    assert controller.load_csvs([csv_path], confirm=False)

    yaw, pitch, roll = opk_to_camera_pose(2.0, -1.0, 90.0)
    image = v.images[0]
    assert image['bearing'] == pytest.approx(yaw)
    assert image[GEOTAG_PITCH_KEY] == pytest.approx(pitch)
    assert image[GEOTAG_ROLL_KEY] == pytest.approx(roll)
    assert image['bearing_quality'] == 'measured'
    assert image['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)
    assert 'bearing' not in v.images[1]
    assert controller.is_active and controller.csv_paths == [csv_path]
    # Caches that read the old pose are told, and the image redrawn.
    assert 'invalidate' in v.aoi_controller.calls
    assert 'load_image' in v.image_load_controller.calls


def test_one_bad_row_costs_only_its_own_image(viewer, tmp_path, flat_agl):
    """The old viewer rejected the whole file over a single bad row."""
    v = viewer("A.JPG", "B.JPG")
    csv_path = tmp_path / "geotags.csv"
    csv_path.write_text("\n".join([
        WINGTRA_HEADER,
        "A.JPG,43.78,-110.72,2190.0,0,0,90,5,10",
        "B.JPG,not-a-number,-110.72,2190.0,0,0,90,5,10",
    ]) + "\n")
    controller = WingtraDataController(v)

    assert controller.load_csvs([str(csv_path)], confirm=False)

    assert 'bearing' in v.images[0]
    assert 'bearing' not in v.images[1]
    assert any("skipped" in toast for toast in v.status_controller.calls)


def test_an_unusable_file_reports_and_changes_nothing(viewer, tmp_path, monkeypatch):
    v = viewer("A.JPG")
    bad = tmp_path / "bad.csv"
    bad.write_text("name,something\nA.JPG,1\n")
    shown = []
    monkeypatch.setattr(QMessageBox, 'critical', staticmethod(lambda *a: shown.append(a[2])))
    controller = WingtraDataController(v)

    assert not controller.load_csvs([str(bad)], confirm=False)

    assert shown and "Missing required columns" in shown[0]
    assert v.images == [{'name': 'A.JPG', 'path': str(tmp_path / "A.JPG")}]
    assert not controller.is_active


def test_no_matching_images_reports_and_changes_nothing(viewer, tmp_path, monkeypatch, flat_agl):
    v = viewer("A.JPG")
    csv_path = _write_geotags(tmp_path, "OTHER.JPG")
    shown = []
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(lambda *a: shown.append(a[2])))
    controller = WingtraDataController(v)

    assert not controller.load_csvs([csv_path], confirm=False)

    assert shown and "OTHER.JPG" in shown[0] and "A.JPG" in shown[0]
    assert 'bearing' not in v.images[0]
    assert flat_agl == []


def test_the_summary_dialog_can_cancel_the_load(viewer, tmp_path, monkeypatch, flat_agl):
    v = viewer("A.JPG")
    csv_path = _write_geotags(tmp_path, "A.JPG")
    reports = []

    class _Dialog:
        def __init__(self, parent, report, distance_unit='ft'):
            reports.append((report, distance_unit))

        def exec(self):
            return QDialog.Rejected

    monkeypatch.setattr(MODULE, 'WingtraDataDialog', _Dialog)
    v.settings_service.set_setting('DistanceUnit', 'Meters')
    controller = WingtraDataController(v)

    assert not controller.load_csvs([csv_path], confirm=True)

    (report, unit), = reports
    assert report.matched_results == 1 and unit == 'm'
    assert 'bearing' not in v.images[0]
    assert _saved_link(v) is None


def test_the_terrain_preference_is_read_at_load_time(viewer, tmp_path, flat_agl):
    v = viewer("A.JPG")
    csv_path = _write_geotags(tmp_path, "A.JPG")
    v.settings_service.set_setting('UseTerrainElevation', False)

    WingtraDataController(v).load_csvs([csv_path], confirm=False)

    assert flat_agl == [(1, False)]
    assert _WorkerTerrain.built == [], "nothing is downloaded with terrain off"


def test_a_load_downloads_on_a_worker_and_computes_here(viewer, tmp_path, flat_agl, worker_terrain):
    """The lookups froze the window for minutes on a large flight, so the
    download runs on a worker; the arithmetic needs the geoid, whose PROJ
    state is thread-affine, so it runs here, cache-only, with the viewer's
    shared terrain service."""
    v = viewer("A.JPG", "B.JPG")

    WingtraDataController(v).load_csvs([_write_geotags(tmp_path, "A.JPG", "B.JPG")], confirm=False)

    (built,) = worker_terrain.built
    assert built.thread != threading.get_ident()
    assert built.enable_geoid is False
    assert built.closed
    # Beneath each frame, cache first, then downloaded.
    assert built.points == [(43.78, -110.72, True), (43.78, -110.72, False)] * 2
    # Once from the cache as it stood, once more after the download.
    assert flat_agl == [(2, True), (2, True)]
    for call in flat_agl.details:
        assert call['thread'] is threading.main_thread()
        assert call['offline_only'] is True
        # compute_agl's default: the viewer's shared service, which owns the geoid.
        assert call.get('terrain_service') is None
    assert v.images[0]['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)


def test_a_warm_cache_downloads_nothing(viewer, tmp_path, flat_agl, worker_terrain):
    flat_agl.warm = {(43.78, -110.72)}
    v = viewer("A.JPG", "B.JPG")

    assert WingtraDataController(v).load_csvs([_write_geotags(tmp_path, "A.JPG", "B.JPG")], confirm=False)

    assert worker_terrain.built == []
    assert flat_agl == [(2, True)]
    assert v.images[1]['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)


def test_only_what_the_cache_lacks_is_downloaded(viewer, tmp_path, flat_agl, worker_terrain):
    flat_agl.warm = {(43.78, -110.72)}
    v = viewer("A.JPG", "B.JPG")
    csv_path = _write_geotags(tmp_path, "A.JPG", "B.JPG", points={"B.JPG": (43.79, -110.73)})

    assert WingtraDataController(v).load_csvs([csv_path], confirm=False)

    (built,) = worker_terrain.built
    assert {(lat, lon) for lat, lon, _offline in built.points} == {(43.79, -110.73)}
    for image in v.images:
        assert image['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)


def test_offline_only_downloads_nothing(viewer, tmp_path, flat_agl, worker_terrain, monkeypatch):
    offline = _ElevationBySource(None)
    offline.offline_only = True
    _shared_terrain(monkeypatch, offline)
    v = viewer("A.JPG")

    assert WingtraDataController(v).load_csvs([_write_geotags(tmp_path, "A.JPG")], confirm=False)

    assert worker_terrain.built == []
    assert flat_agl == [(1, True)]
    assert 'wingtra_agl_ft' not in v.images[0]
    assert 'bearing' in v.images[0]


def test_a_failed_download_still_loads_from_the_cache(viewer, tmp_path, flat_agl, monkeypatch):
    def unreachable(**kwargs):
        raise RuntimeError("no network")

    monkeypatch.setattr('core.services.terrain.TerrainService', unreachable)
    v = viewer("A.JPG")

    assert WingtraDataController(v).load_csvs([_write_geotags(tmp_path, "A.JPG")], confirm=False)

    # The cache is read again after the attempt; it holds nothing new.
    assert flat_agl == [(1, True), (1, True)]
    assert 'wingtra_agl_ft' not in v.images[0]
    assert 'bearing' in v.images[0]


def test_an_agl_failure_still_applies_the_headings(viewer, tmp_path, monkeypatch, worker_terrain):
    def broken(rows, **kwargs):
        raise RuntimeError("no DEM")

    monkeypatch.setattr(MODULE, 'compute_agl', broken)
    _shared_terrain(monkeypatch, _UI_TERRAIN)
    v = viewer("A.JPG")

    assert WingtraDataController(v).load_csvs([_write_geotags(tmp_path, "A.JPG")], confirm=False)

    assert 'bearing' in v.images[0]
    assert 'wingtra_agl_ft' not in v.images[0]


def test_the_worker_reports_progress_and_honours_cancel(qtbot, monkeypatch, worker_terrain):
    from PySide6.QtCore import QCoreApplication

    seen = []
    holder = {}

    class _Cancelling(_WorkerTerrain):
        def get_elevation(self, lat, lon, offline_only=False):
            # The operator presses Cancel during the first lookup.
            holder['worker'].cancel()
            return super().get_elevation(lat, lon, offline_only)

    monkeypatch.setattr('core.services.terrain.TerrainService', _Cancelling)
    worker = AglTerrainWorker([(30.0, -97.0)] * 3, MagicMock())
    holder['worker'] = worker
    worker.progressed.connect(seen.append)
    with qtbot.waitSignal(worker.finished, timeout=5000):
        worker.start()
    worker.wait()
    QCoreApplication.processEvents()

    assert worker.error is None
    assert worker.cancelled
    assert worker.reached == 1
    assert seen == [1]
    (built,) = _Cancelling.built
    assert built.closed


def test_a_cancelled_load_says_which_rows_were_not_looked_up(viewer, tmp_path, monkeypatch, worker_terrain):
    """A cancelled row is not a row the DEM could not answer for."""
    holder = {}

    class _Cancelling(_WorkerTerrain):
        def get_elevation(self, lat, lon, offline_only=False):
            holder['controller']._load_worker.cancel()
            return super().get_elevation(lat, lon, offline_only)

    monkeypatch.setattr('core.services.terrain.TerrainService', _Cancelling)
    _shared_terrain(monkeypatch, _ElevationBySource(None))
    v = viewer("A.JPG", "B.JPG", "C.JPG")
    controller = WingtraDataController(v)
    holder['controller'] = controller

    assert controller.load_csvs([_write_geotags(tmp_path, "A.JPG", "B.JPG", "C.JPG")], confirm=False)

    issues = [row.agl_issue for row in controller.assignment.rows()]
    assert sorted(issues) == sorted([AGL_NO_TERRAIN, AGL_CANCELLED, AGL_CANCELLED])
    assert 'bearing' in v.images[2]


# ---------------------------------------------------------------------------
# recomputing the AGL after the elevation source changed
# ---------------------------------------------------------------------------

def _settle(qtbot, controller):
    qtbot.waitUntil(lambda: not controller.is_recomputing(), timeout=5000)


def _loaded(viewer, tmp_path, monkeypatch, elevation_m):
    """Two images loaded from one CSV at 2190 m, against a shared DEM
    answering *elevation_m*."""
    terrain = _shared_terrain(monkeypatch, _ElevationBySource(elevation_m))
    v = viewer("A.JPG", "B.JPG")
    v.gps_map_controller = SimpleNamespace(gps_data=[{'index': 0}, {'index': 1}])
    controller = WingtraDataController(v)
    assert controller.load_csvs([_write_geotags(tmp_path, "A.JPG", "B.JPG")], confirm=False)
    return controller, terrain


def test_a_new_source_recomputes_the_agl(viewer, tmp_path, monkeypatch, qtbot, worker_terrain):
    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent
    assert v.images[0]['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)

    terrain.elevation_m = 2140.0
    assert controller.recompute_agl() is True
    _settle(qtbot, controller)

    for image in v.images:
        assert image['wingtra_agl_ft'] == pytest.approx(50.0 * METERS_TO_FEET)
    assert v.gps_map_controller.gps_data[0]['wingtra_agl_ft'] == pytest.approx(50.0 * METERS_TO_FEET)
    assert 'invalidate' in v.aoi_controller.calls


def test_a_source_with_no_answer_drops_the_old_agl(viewer, tmp_path, monkeypatch, qtbot, worker_terrain):
    """The old source's AGL must not survive beside the new source's GSDs."""
    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent

    terrain.elevation_m = None
    controller.recompute_agl()
    _settle(qtbot, controller)

    for image in v.images:
        assert 'wingtra_agl_ft' not in image
        assert 'bearing' in image          # the CSV's heading still applies
    assert v.gps_map_controller.gps_data[0]['wingtra_agl_ft'] is None


def test_nothing_loaded_means_nothing_to_recompute(viewer, monkeypatch, worker_terrain):
    looked_up = []
    monkeypatch.setattr('core.services.image.WingtraDataService.get_terrain_service',
                        lambda logger=None: looked_up.append(True))
    controller = WingtraDataController(viewer("A.JPG"))

    assert controller.recompute_agl() is False
    assert looked_up == []
    assert worker_terrain.built == []


def test_the_recompute_downloads_on_a_worker_without_the_geoid(viewer, tmp_path, monkeypatch, qtbot,
                                                               worker_terrain):
    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    worker_terrain.built = []
    terrain.reads = []

    controller.recompute_agl()
    _settle(qtbot, controller)

    (built,) = worker_terrain.built
    assert built.thread != threading.get_ident()
    assert built.enable_geoid is False
    assert built.closed
    assert built.points == [(43.78, -110.72, True), (43.78, -110.72, False)] * 2
    # The arithmetic on the UI thread read the cache only.
    assert terrain.reads == [True, True]


def test_the_current_agl_stands_until_the_new_data_lands(viewer, tmp_path, monkeypatch, qtbot, worker_terrain):
    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent
    worker_terrain.gate = gate = threading.Event()
    terrain.elevation_m = 2140.0

    controller.recompute_agl()
    assert controller.is_recomputing()
    assert v.images[0]['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)

    gate.set()
    _settle(qtbot, controller)
    assert v.images[0]['wingtra_agl_ft'] == pytest.approx(50.0 * METERS_TO_FEET)


def test_the_viewer_is_told_when_the_new_agl_is_in(viewer, tmp_path, monkeypatch, qtbot, worker_terrain):
    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent
    told = []
    v.on_wingtra_agl_recomputed = lambda: told.append(v.images[0].get('wingtra_agl_ft'))
    terrain.elevation_m = 2140.0

    controller.recompute_agl()
    _settle(qtbot, controller)

    assert told == [pytest.approx(50.0 * METERS_TO_FEET)]


def test_a_change_during_the_download_downloads_again(viewer, tmp_path, monkeypatch, qtbot, worker_terrain):
    """The source changed twice: the first download may be for the old one."""
    controller, _terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    worker_terrain.built = []
    worker_terrain.gate = gate = threading.Event()
    told = []
    controller.parent.on_wingtra_agl_recomputed = lambda: told.append(True)

    controller.recompute_agl()
    controller.recompute_agl()
    controller.recompute_agl()
    gate.set()
    _settle(qtbot, controller)

    assert len(worker_terrain.built) == 2
    assert told == [True]


def test_a_set_changed_during_the_download_is_recomputed_whole(viewer, tmp_path, monkeypatch, qtbot,
                                                               worker_terrain):
    """A load during the download keeps CSVs whose AGLs predate the change;
    the recompute must not be dropped for them."""
    from core.services.image.WingtraDataService import assign_geotags

    controller, terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent
    worker_terrain.built = []
    worker_terrain.gate = gate = threading.Event()
    terrain.elevation_m = 2140.0
    told = []
    v.on_wingtra_agl_recomputed = lambda: told.append(True)

    controller.recompute_agl()
    controller._apply(controller.sources, assign_geotags(controller.sources, list(controller._image_dicts())))
    gate.set()
    _settle(qtbot, controller)

    assert len(worker_terrain.built) == 2
    assert told == [True]
    assert v.images[0]['wingtra_agl_ft'] == pytest.approx(50.0 * METERS_TO_FEET)


def test_geotags_removed_during_the_download_stay_removed(viewer, tmp_path, monkeypatch, qtbot,
                                                          worker_terrain):
    controller, _terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    v = controller.parent
    worker_terrain.gate = gate = threading.Event()
    told = []
    v.on_wingtra_agl_recomputed = lambda: told.append(True)

    controller.recompute_agl()
    controller.remove_geotags()
    gate.set()
    _settle(qtbot, controller)

    assert told == []
    assert all('wingtra_agl_ft' not in image for image in v.images)


def test_stop_waits_for_the_download_and_applies_nothing(viewer, tmp_path, monkeypatch, qtbot,
                                                         worker_terrain):
    controller, _terrain = _loaded(viewer, tmp_path, monkeypatch, elevation_m=2090.0)
    worker_terrain.gate = gate = threading.Event()
    told = []
    controller.parent.on_wingtra_agl_recomputed = lambda: told.append(True)

    controller.recompute_agl()
    worker = controller._agl_worker
    threading.Timer(0.2, gate.set).start()
    controller.stop()

    assert not worker.isRunning()
    _settle(qtbot, controller)
    assert told == []


def test_stop_with_nothing_running_is_safe(viewer):
    controller = WingtraDataController(viewer("A.JPG"))
    controller.stop()
    assert not controller.is_recomputing()


# ---------------------------------------------------------------------------
# reloading, several flights, removing
# ---------------------------------------------------------------------------

def test_a_replacement_csv_leaves_nothing_of_the_old_one(viewer, tmp_path, flat_agl):
    """A reload that no longer covers an image used to leave that image's
    old bearing and AGL in place."""
    v = viewer("A.JPG", "B.JPG")
    old = _write_geotags(tmp_path, "A.JPG", "B.JPG", file_name="old.csv", kappa=10.0)
    new = _write_geotags(tmp_path, "A.JPG", file_name="new.csv", kappa=200.0)
    controller = WingtraDataController(v)
    controller.load_csvs([old], confirm=False)

    controller.load_csvs([new], confirm=False)

    assert controller.csv_paths == [new]
    assert v.images[0]['bearing'] == pytest.approx(kappa_to_bearing(200.0))
    assert 'bearing' not in v.images[1]
    assert 'wingtra_agl_ft' not in v.images[1]


def test_another_flights_csv_loads_beside_the_first(viewer, tmp_path, flat_agl):
    one, two = tmp_path / "flight1", tmp_path / "flight2"
    one.mkdir()
    two.mkdir()
    v = viewer("DSC00001.JPG", folder=tmp_path)
    v.images = [{'name': 'DSC00001.JPG', 'path': str(one / "DSC00001.JPG")},
                {'name': 'DSC00001.JPG', 'path': str(two / "DSC00001.JPG")}]
    first = _write_geotags(one, "DSC00001.JPG", kappa=10.0)
    second = _write_geotags(two, "DSC00001.JPG", kappa=200.0)
    controller = WingtraDataController(v)

    controller.load_csvs([first], confirm=False)
    controller.load_csvs([second], confirm=False)

    assert sorted(controller.csv_paths) == sorted([first, second])
    assert v.images[0]['bearing'] == pytest.approx(kappa_to_bearing(10.0))
    assert v.images[1]['bearing'] == pytest.approx(kappa_to_bearing(200.0))
    assert _saved_link(v)['csv_paths'] == controller.csv_paths


def test_removing_restores_the_images_and_is_remembered(viewer, tmp_path, flat_agl):
    v = viewer("A.JPG")
    v.images[0]['bearing'] = 42.0
    v.images[0]['bearing_quality'] = 'track'
    quiet = {'path': str(tmp_path / "QUIET.JPG"), 'name': "QUIET.JPG"}
    v.source_images = [v.images[0], quiet]
    controller = WingtraDataController(v)
    controller.load_csvs([_write_geotags(tmp_path, "A.JPG", "QUIET.JPG")], confirm=False)

    controller.remove_geotags()

    assert v.images[0] == {'name': 'A.JPG', 'path': str(tmp_path / "A.JPG"),
                           'bearing': 42.0, 'bearing_quality': 'track'}
    assert quiet == {'path': str(tmp_path / "QUIET.JPG"), 'name': "QUIET.JPG"}
    assert not controller.is_active
    assert _saved_link(v)['status'] == GEOTAGS_DECLINED


@pytest.mark.parametrize('action, expected', [
    (ACTION_REMOVE, 'removed'), (ACTION_LOAD_ANOTHER, 'prompted'), (None, 'nothing'),
])
def test_the_shortcut_offers_load_or_remove_once_loaded(viewer, tmp_path, flat_agl, monkeypatch,
                                                        action, expected):
    v = viewer("A.JPG")
    controller = WingtraDataController(v)
    controller.load_csvs([_write_geotags(tmp_path, "A.JPG")], confirm=False)
    happened = []
    monkeypatch.setattr(controller, '_ask_loaded_action', lambda: action)
    monkeypatch.setattr(controller, 'prompt_and_load_csv', lambda *a: happened.append('prompted'))
    monkeypatch.setattr(controller, 'remove_geotags', lambda: happened.append('removed'))

    controller.on_shortcut()

    assert happened == ([] if expected == 'nothing' else [expected])


def test_the_shortcut_prompts_when_nothing_is_loaded(viewer, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG"))
    happened = []
    monkeypatch.setattr(controller, 'prompt_and_load_csv', lambda *a: happened.append('prompted'))

    controller.on_shortcut()

    assert happened == ['prompted']


def test_the_loaded_action_box_offers_both_choices(viewer, tmp_path, flat_agl, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG"))
    controller.load_csvs([_write_geotags(tmp_path, "A.JPG")], confirm=False)
    buttons = []

    def fake_exec(box):
        buttons.extend(b.text() for b in box.buttons())
        return 0

    monkeypatch.setattr(QMessageBox, 'exec', fake_exec)

    assert controller._ask_loaded_action() is None
    assert any("Load Another" in b for b in buttons)
    assert any("Remove Geotags" in b for b in buttons)


# ---------------------------------------------------------------------------
# the GPS map's copy
# ---------------------------------------------------------------------------

def test_gps_map_entries_follow_loads_and_removals(viewer, tmp_path, flat_agl):
    """The GPS map keeps its own list: result entries by index, the flight's
    other frames by path."""
    v = viewer("A.JPG", "B.JPG")
    quiet = {'path': str(tmp_path / "QUIET.JPG"), 'name': "QUIET.JPG"}
    v.source_images = [v.images[0], v.images[1], quiet]

    class _Gps:
        gps_data = [{'index': 0}, {'index': 1}, {'image_path': str(tmp_path / "QUIET.JPG")}]

    v.gps_map_controller = _Gps()
    controller = WingtraDataController(v)
    controller.load_csvs([_write_geotags(tmp_path, "A.JPG", "QUIET.JPG", kappa=90.0)], confirm=False)

    entries = v.gps_map_controller.gps_data
    assert entries[0]['bearing'] == pytest.approx(kappa_to_bearing(90.0))
    assert entries[0]['wingtra_agl_ft'] == pytest.approx(100.0 * METERS_TO_FEET)
    assert entries[0][GEOTAG_PITCH_KEY] == pytest.approx(-90.0)
    assert entries[1]['bearing'] is None
    assert entries[2]['bearing'] == pytest.approx(kappa_to_bearing(90.0))

    controller.remove_geotags()

    assert entries[0]['bearing'] is None
    assert entries[0]['wingtra_agl_ft'] is None
    assert entries[2]['bearing'] is None


# ---------------------------------------------------------------------------
# finding the geotags when the results open
# ---------------------------------------------------------------------------

def _candidate(path, matched=2, rows=2, covered=('a', 'b')):
    return WingtraCsvCandidate(path=path, row_count=rows, matched_count=matched, covered=frozenset(covered))


class _Asked:
    """Stands in for the dialogs and the loader, recording what was asked."""

    def __init__(self, monkeypatch, controller, *, answer=None, item=None,
                 candidates=(), wingtra=False, needs_geotags=True):
        self.questions = []
        self.item_prompts = []
        self.loaded = []
        self.browsed = []
        self.searched = []

        def question(parent, title, text, *args):
            self.questions.append(text)
            return answer

        def get_item(parent, title, text, items, *args):
            self.item_prompts.append(items)
            if item is None:
                return '', False
            return items[item], True

        def search(paths):
            self.searched.append(list(paths))
            return list(candidates)

        def load(paths, confirm, quiet=False, replace_all=False):
            self.loaded.append((list(paths), confirm))
            return True

        monkeypatch.setattr(QMessageBox, 'question', staticmethod(question))
        monkeypatch.setattr(QInputDialog, 'getItem', staticmethod(get_item))
        monkeypatch.setattr(MODULE, 'find_wingtra_csvs', search)
        monkeypatch.setattr(MODULE, 'is_wingtra_image', lambda path: wingtra)
        monkeypatch.setattr(MODULE, 'imagery_needs_geotags', lambda paths, sample=3: needs_geotags)
        monkeypatch.setattr(controller, 'load_csvs', load)
        monkeypatch.setattr(controller, 'prompt_and_load_csv', lambda start_dir=None: self.browsed.append(start_dir))


def test_a_geotags_file_is_offered_and_loaded_on_yes(viewer, tmp_path, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG", "B.JPG"))
    csv_path = str(tmp_path / "geotags.csv")
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.Yes, candidates=[_candidate(csv_path)])

    controller.auto_load_on_open()

    assert len(asked.questions) == 1
    assert asked.questions[0].startswith("Wingtra geotags found - Load?")
    assert csv_path in asked.questions[0]
    # Already agreed to: no second confirmation dialog.
    assert asked.loaded == [([csv_path], False)]


def test_each_flights_csv_is_offered_together(viewer, tmp_path, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG"))
    first, second = str(tmp_path / "one.csv"), str(tmp_path / "two.csv")
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.Yes,
                   candidates=[_candidate(first, covered=('a',)), _candidate(second, covered=('b',))])

    controller.auto_load_on_open()

    assert first in asked.questions[0] and second in asked.questions[0]
    assert asked.loaded == [([first, second], False)]


def test_declining_the_offer_is_remembered(viewer, tmp_path, monkeypatch):
    v = viewer("A.JPG")
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.No,
                   candidates=[_candidate(str(tmp_path / "geotags.csv"))])

    controller.auto_load_on_open()

    assert asked.loaded == []
    # Saved to disk, not just held in memory.
    assert _saved_link(v)['status'] == GEOTAGS_DECLINED


def test_declined_results_are_not_asked_again(viewer, monkeypatch):
    v = viewer("A.JPG")
    v.xml_service.set_wingtra_geotags([], GEOTAGS_DECLINED)
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, candidates=[_candidate("x.csv")], wingtra=True)

    controller.auto_load_on_open()

    assert (asked.questions, asked.searched, asked.loaded) == ([], [], [])
    assert controller.geotags_expected() is False


def test_linked_results_reload_every_csv_without_asking(viewer, tmp_path, monkeypatch):
    v = viewer("A.JPG")
    first = _write_geotags(tmp_path, "A.JPG", file_name="one.csv")
    second = _write_geotags(tmp_path, "A.JPG", file_name="two.csv")
    v.xml_service.set_wingtra_geotags([first, second], GEOTAGS_LOADED)
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller)

    controller.auto_load_on_open()

    assert asked.questions == [] and asked.searched == []
    assert asked.loaded == [([first, second], False)]


def test_a_linked_csv_that_has_moved_falls_back_to_a_search(viewer, tmp_path, monkeypatch):
    v = viewer("A.JPG")
    v.xml_service.set_wingtra_geotags([str(tmp_path / "moved.csv")], GEOTAGS_LOADED)
    controller = WingtraDataController(v)
    found = str(tmp_path / "here.csv")
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.Yes, candidates=[_candidate(found)])

    controller.auto_load_on_open()

    assert asked.searched == [[str(tmp_path / "A.JPG")]]
    assert asked.loaded == [([found], False)]


def test_competing_files_let_the_operator_choose(viewer, tmp_path, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG", "B.JPG"))
    full = str(tmp_path / "full.csv")
    partial = str(tmp_path / "partial.csv")
    asked = _Asked(monkeypatch, controller, item=2,
                   candidates=[_candidate(full, 2, covered=('a', 'b')),
                               _candidate(partial, 1, covered=('a',))])

    controller.auto_load_on_open()

    assert asked.item_prompts == [["full.csv (2 images match)", "full.csv (2 images match)",
                                   "partial.csv (1 images match)"]]
    assert asked.loaded == [([partial], False)]


def test_cancelling_the_choice_declines(viewer, monkeypatch):
    v = viewer("A.JPG")
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, item=None,
                   candidates=[_candidate("a.csv"), _candidate("b.csv", 1, covered=('a',))])

    controller.auto_load_on_open()

    assert asked.loaded == []
    assert _saved_link(v)['status'] == GEOTAGS_DECLINED


def test_wingtra_imagery_without_a_csv_offers_to_browse(viewer, tmp_path, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG"))
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.Yes, wingtra=True)

    controller.auto_load_on_open()

    assert len(asked.questions) == 1
    assert asked.questions[0].startswith("Load the Wingtra geotags CSV?")
    # The file dialog opens where the imagery is.
    assert asked.browsed == [str(tmp_path)]


def test_declining_to_browse_is_remembered(viewer, monkeypatch):
    v = viewer("A.JPG")
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.No, wingtra=True)

    controller.auto_load_on_open()

    assert asked.browsed == []
    assert _saved_link(v)['status'] == GEOTAGS_DECLINED


def test_imagery_with_its_own_pose_is_not_offered_a_csv(viewer, tmp_path, monkeypatch):
    """A DJI flight with a yaw/pitch/roll CSV beside it was offered that CSV,
    whose yaw then mirrored every heading."""
    v = viewer("DJI_0001.JPG")
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, answer=QMessageBox.Yes,
                   candidates=[_candidate(str(tmp_path / "geotags.csv"))], needs_geotags=False)

    controller.auto_load_on_open()

    assert (asked.questions, asked.searched, asked.loaded) == ([], [], [])
    assert _saved_link(v) is None
    assert controller.geotags_expected() is False


def test_other_imagery_without_a_csv_is_left_alone(viewer, monkeypatch):
    v = viewer("IMG_0001.JPG")
    controller = WingtraDataController(v)
    asked = _Asked(monkeypatch, controller, wingtra=False)

    controller.auto_load_on_open()

    assert (asked.questions, asked.browsed, asked.loaded) == ([], [], [])
    assert _saved_link(v) is None


def test_geotags_are_expected_when_a_csv_will_be_offered(viewer, tmp_path, monkeypatch):
    """Bearing recovery asks for a track log; it must not do that before the
    geotags that supply the headings have been offered."""
    controller = WingtraDataController(viewer("A.JPG"))
    _Asked(monkeypatch, controller, candidates=[_candidate(str(tmp_path / "g.csv"))])

    assert controller.geotags_expected() is True


def test_geotags_are_expected_for_a_linked_csv(viewer, tmp_path):
    v = viewer("A.JPG")
    v.xml_service.set_wingtra_geotags([_write_geotags(tmp_path, "A.JPG")], GEOTAGS_LOADED)

    assert WingtraDataController(v).geotags_expected() is True


def test_browsing_opens_in_the_given_folder(viewer, tmp_path, monkeypatch):
    controller = WingtraDataController(viewer("A.JPG"))
    opened_in = []

    def get_open_file_name(parent, title, folder, *args):
        opened_in.append(folder)
        return '', ''

    monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(get_open_file_name))
    controller.parent.settings_service.set_setting('LastWingtraFolder', str(tmp_path.parent))

    assert controller.prompt_and_load_csv(str(tmp_path)) is False
    assert opened_in == [str(tmp_path)]


# ---------------------------------------------------------------------------
# end to end, with the real XML link
# ---------------------------------------------------------------------------

def test_open_accept_and_reopen_end_to_end(viewer, tmp_path, monkeypatch, flat_agl):
    """Real CSV, real ADIAT_Data.xml: the first open asks and applies the
    pose; reopening the same results reloads it without asking."""
    asked = []

    def question(parent, title, text, *args):
        asked.append(text)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, 'question', staticmethod(question))
    monkeypatch.setattr(MODULE, 'imagery_needs_geotags', lambda paths, sample=3: True)
    csv_path = _write_geotags(tmp_path, "A.JPG", "B.JPG", kappa=90.0)

    first = viewer("A.JPG", "B.JPG")
    WingtraDataController(first).auto_load_on_open()

    assert len(asked) == 1
    assert first.images[0]['bearing'] == pytest.approx(270.0)
    # The link is stored relative to the results folder, so it survives a move.
    assert 'path="Flight 1 geotags.csv"' in open(first.xml_path).read()

    reopened = viewer("A.JPG", "B.JPG")
    controller = WingtraDataController(reopened)
    controller.auto_load_on_open()

    assert len(asked) == 1, "a linked CSV reloads without asking again"
    assert controller.csv_paths == [csv_path]
    assert reopened.images[1]['bearing'] == pytest.approx(270.0)


def test_frames_without_aois_get_the_geotags_too(viewer, tmp_path, flat_agl):
    """Coverage extent and POD run over every frame of the flight, not just
    the results. A frame with no AOI is a separate dict in source_images; a
    frame with an AOI is the same dict in both lists."""
    v = viewer("A.JPG")
    quiet = {'path': str(tmp_path / "QUIET.JPG"), 'name': "QUIET.JPG", 'has_aoi': False}
    v.source_images = [v.images[0], quiet]
    controller = WingtraDataController(v)

    assert controller.load_csvs([_write_geotags(tmp_path, "A.JPG", "QUIET.JPG", kappa=90.0)], confirm=False)

    assert v.images[0]['bearing'] == pytest.approx(270.0)
    assert quiet['bearing'] == pytest.approx(270.0)
    assert quiet['wingtra_agl_ft'] == pytest.approx(328.084)


# ---------------------------------------------------------------------------
# the summary dialog
# ---------------------------------------------------------------------------

def test_the_dialog_shows_counts_problems_and_range(qtbot):
    from core.services.image.WingtraDataService import AglSummary, GeotagLoadReport
    from core.views.images.viewer.dialogs.WingtraDataDialog import WingtraDataDialog

    report = GeotagLoadReport(
        files=["/data/geotags.csv"], result_count=10, matched_results=8,
        matched_source_only=40, unmatched_results=2, unmatched_csv=1, ambiguous=0,
        errors=["Row 5: B.JPG: latitude is not a number"], replaced_files=[],
        agl=AglSummary(computed=40, min_m=100.0, max_m=120.0, issues={AGL_NO_GEOID: 8}))

    dialog = WingtraDataDialog(None, report, distance_unit='m')
    qtbot.addWidget(dialog)

    assert dialog.matchedValueLabel.text() == "8 of 10"
    assert dialog.aglRangeValueLabel.text() == "100 to 120 m"
    assert "latitude is not a number" in dialog.skippedDetailsEdit.toPlainText()
    assert "geoid" in dialog.altitudeIssuesLabel.text()
    assert dialog.summaryFormLayout.isRowVisible(dialog.sourceOnlyLabel)
    assert not dialog.summaryFormLayout.isRowVisible(dialog.ambiguousLabel)
    assert not dialog.summaryFormLayout.isRowVisible(dialog.replacedLabel)
    assert dialog.buttonBox.button(dialog.buttonBox.StandardButton.Ok).text() == "Apply Geotags"


def test_the_dialog_converts_the_range_to_feet(qtbot):
    from core.services.image.WingtraDataService import AglSummary, GeotagLoadReport
    from core.views.images.viewer.dialogs.WingtraDataDialog import WingtraDataDialog

    report = GeotagLoadReport(
        files=["g.csv"], result_count=1, matched_results=1, matched_source_only=0,
        unmatched_results=0, unmatched_csv=0, ambiguous=0, errors=[], replaced_files=[],
        agl=AglSummary(computed=1, min_m=100.0, max_m=100.0, issues={}))

    dialog = WingtraDataDialog(None, report)
    qtbot.addWidget(dialog)

    assert dialog.aglRangeValueLabel.text() == "328 to 328 ft"
    assert not dialog.altitudeIssuesLabel.isVisibleTo(dialog)
