"""GPS map footprint: cache-only on the UI thread, filled by the prefetch.

The map projects the current image's footprint with cache-only DEM reads.
When a read misses, it announces the plan it projected with; the viewer's
terrain prefetch runs that plan on a worker with downloads allowed, and the
map redraws when the data lands. These tests drive a real GPSMapView with
fake metadata and a fake DEM, standing in for the worker with the service
call it makes.
"""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

import core.services.image.AltitudeAnchorService as anchor_module
import core.views.images.viewer.widgets.GPSMapView as gmv
from core.services.image.ImageService import ImageService
from core.services.image.FootprintService import (
    FootprintPlan, fetch_footprint_terrain, project_frame, project_view)

from ._map_view_helpers import LAT0, flight, make_view


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class _Metadata:
    """A nadir frame 120 m up, 420 m MSL; images ending B.JPG have no camera."""

    pose_kwargs = staticmethod(ImageService.pose_kwargs)

    def __init__(self, path, mask_path=None, calculated_bearing=None,
                 calculated_pitch=None, calculated_roll=None, **kwargs):
        self.path = path
        self.calculated_bearing = calculated_bearing
        self.calculated_pitch = calculated_pitch
        self.calculated_roll = calculated_roll

    def get_average_gsd(self, custom_altitude_ft=None, use_terrain=True, offline_only=False):
        return 4.5

    def get_image_size(self):
        return 4000, 3000

    def get_camera_intrinsics(self):
        if self.path.endswith('B.JPG'):
            return None
        return {'focal_length_mm': 8.8, 'sensor_width_mm': 13.2, 'sensor_height_mm': 8.8}

    def get_camera_pitch(self):
        return -90.0

    def get_camera_yaw(self):
        return 20.0

    def get_gimbal_roll(self):
        return 0.0

    def get_roll_axis_azimuth(self):
        return None

    def get_relative_altitude(self, unit='m'):
        return 120.0

    def get_asl_altitude(self, unit='m'):
        return 420.0

    def get_gps_altitude(self, unit='m'):
        # The footprint plan starts its geoid chain from the raw EXIF value.
        return 420.0

    def invalidate_terrain_results(self):
        pass


class _Dem:
    """A slope behind a point cache, with a geoid. Online reads always answer."""

    enabled = True

    def __init__(self):
        self.cached = set()
        self.reads = []
        self.geoid = -25.0

    def get_geoid_undulation(self, lat, lon, offline_only=False):
        return self.geoid

    def get_elevation(self, lat, lon, offline_only=False):
        self.reads.append(((lat, lon), offline_only))
        if (lat, lon) in self.cached or not offline_only:
            self.cached.add((lat, lon))
            north_m = (lat - LAT0) * 111_320.0
            return SimpleNamespace(source='terrain', elevation_m=300.0 + 0.4 * north_m,
                                   resolution_m=30.0)
        return SimpleNamespace(source='none', elevation_m=None, resolution_m=None)


@pytest.fixture
def dem(monkeypatch):
    dem = _Dem()
    monkeypatch.setattr(gmv, 'ImageService', _Metadata)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: dem)
    return dem


@pytest.fixture(autouse=True)
def anchors(monkeypatch):
    """The viewer's flight-anchor registry: no anchor unless a test sets one."""
    registry = SimpleNamespace(elevation=None, calls=[])

    def mission_anchor_elevation(offline_only=True, image_path=None):
        registry.calls.append((image_path, offline_only))
        return registry.elevation

    monkeypatch.setattr(anchor_module, 'mission_anchor_elevation', mission_anchor_elevation)
    return registry


def _view(qtbot, tmp_path):
    data = flight()
    data[0]['image_path'] = '/x/A.JPG'
    data[1]['image_path'] = '/x/B.JPG'
    view = make_view(qtbot, tmp_path, data=data, current=None)
    wanted = []
    view.footprint_terrain_wanted.connect(wanted.append)
    return view, wanted


def test_a_footprint_that_missed_the_cache_asks_for_its_terrain(app, qtbot, tmp_path, dem):
    view, wanted = _view(qtbot, tmp_path)

    view.set_current_image(0)

    (plan,) = wanted
    assert isinstance(plan, FootprintPlan)
    assert plan.image_path == '/x/A.JPG'
    assert (plan.camera.lat, plan.camera.lon) == (view.gps_data[0]['latitude'],
                                                  view.gps_data[0]['longitude'])
    assert plan.camera.yaw_deg == 20.0
    assert plan.reported_agl_m == 120.0
    # MSL less the geoid: read here, on the UI thread, where PROJ may be used.
    assert plan.geoid_corrected_alt_m == 445.0
    assert plan.anchor_elevation_m is None
    assert plan.view_px is None
    # The image's own ATO, which the low-altitude rescue may replace.
    assert plan.altitude_is_ato is True
    # Every read the map made was cache-only.
    assert all(offline for _point, offline in dem.reads)


def test_the_footprint_is_based_on_the_flight_anchor(app, qtbot, tmp_path, dem, anchors):
    """The image path's one altitude model, as AOI geolocation uses it."""
    anchors.elevation = 290.0
    view, wanted = _view(qtbot, tmp_path)

    view.set_current_image(0)

    (plan,) = wanted
    assert plan.anchor_elevation_m == 290.0
    # The flight's anchor, cache-only on the UI thread.
    assert anchors.calls == [('/x/A.JPG', True)]
    # And the box is refined from it: anchor + altitude, not MSL.
    fetch_footprint_terrain(plan, dem)
    view.refresh_terrain_projection()
    assert view._fov_geo['corners'] == project_frame(plan, _Dem(), offline_only=False).points
    assert view._fov_geo['corners'] != project_frame(
        FootprintPlan(plan.image_path, plan.camera, plan.reported_agl_m, plan.absolute_alt_m,
                      geoid_corrected_alt_m=plan.geoid_corrected_alt_m),
        _Dem(), offline_only=False).points


def test_a_terrain_referenced_altitude_is_not_added_to_the_anchor(app, qtbot, tmp_path, dem, anchors):
    """A Wingtra geotag AGL (or the operator's override) is height above the
    ground flown over, not above the takeoff point: anchor + it put the
    camera too high by the takeoff-to-frame relief, and the box off the AOI
    markers, which already leave the anchor out for it."""
    anchors.elevation = 290.0
    view, wanted = _view(qtbot, tmp_path)
    view.gps_data[0]['wingtra_agl_ft'] = 300.0

    view.set_current_image(0)

    (plan,) = wanted
    assert plan.reported_agl_m == pytest.approx(300.0 / 3.28084)
    assert plan.anchor_elevation_m is None
    assert anchors.calls == []
    # Nor rescued: it is no takeoff-relative figure that lost its reference.
    assert plan.altitude_is_ato is False
    # The per-frame chain instead: MSL less the geoid, cross-checked.
    assert plan.geoid_corrected_alt_m == 445.0


def test_without_the_geoid_the_raw_msl_figure_is_not_used(app, qtbot, tmp_path, dem):
    dem.geoid = None
    view, wanted = _view(qtbot, tmp_path)

    view.set_current_image(0)

    assert wanted[0].geoid_corrected_alt_m is None


def test_once_the_worker_has_run_the_plan_the_redraw_misses_nothing(app, qtbot, tmp_path, dem):
    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)
    (plan,) = wanted

    assert fetch_footprint_terrain(plan, dem) is True     # the worker
    downloaded = set(dem.cached)
    dem.reads = []
    view.refresh_terrain_projection()                     # its arrival

    assert wanted == [plan]                               # not asked again
    assert {point for point, _offline in dem.reads} <= downloaded
    # The box drawn is the worker's projection, refined onto the slope.
    online = project_frame(plan, _Dem(), offline_only=False)
    assert view._fov_geo['corners'] == online.points
    assert view._fov_cache['terrain_res_m'] == 30.0


def test_the_request_made_while_the_map_was_built_can_be_repeated(app, qtbot, tmp_path, dem):
    """The first footprint is drawn before the controller has connected."""
    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)

    view.request_missing_terrain()

    assert len(wanted) == 2 and wanted[0] is wanted[1]


def test_a_complete_footprint_asks_for_nothing(app, qtbot, tmp_path, dem):
    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)
    fetch_footprint_terrain(wanted[0], dem)
    view.refresh_terrain_projection()

    view.request_missing_terrain()

    assert len(wanted) == 1


def test_moving_to_an_image_without_a_camera_drops_the_request(app, qtbot, tmp_path, dem):
    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)

    view.set_current_image(1)
    view.request_missing_terrain()

    assert len(wanted) == 1


def test_with_terrain_off_nothing_is_read_or_asked_for(app, qtbot, tmp_path, dem, anchors, monkeypatch):
    view, wanted = _view(qtbot, tmp_path)
    monkeypatch.setattr(view, '_use_terrain_enabled', lambda: False)

    view.set_current_image(0)
    view.update_zoom_fov_box(QRectF(1000.0, 800.0, 1500.0, 1000.0))

    assert wanted == []
    assert dem.reads == []
    assert anchors.calls == []
    plan = view._fov_cache['plan']
    assert (plan.geoid_corrected_alt_m, plan.anchor_elevation_m) == (None, None)
    assert view.zoom_fov_box is not None


ZOOM = QRectF(1000.0, 800.0, 1500.0, 1000.0)
ZOOM_PX = ((1000.0, 800.0), (2500.0, 800.0), (2500.0, 1800.0), (1000.0, 1800.0))


def _footprint_fetched(qtbot, tmp_path, dem):
    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)
    fetch_footprint_terrain(wanted[0], dem)
    view.refresh_terrain_projection()
    dem.reads = []
    return view, wanted


def test_a_zoom_box_that_missed_asks_for_its_terrain(app, qtbot, tmp_path, dem):
    """The footprint's fetch does not cover the box: its points are its own."""
    view, wanted = _footprint_fetched(qtbot, tmp_path, dem)

    view.update_zoom_fov_box(ZOOM)

    assert view.zoom_fov_box is not None
    # Cache-only, every read: it runs on every pan and zoom.
    assert dem.reads and all(offline for _point, offline in dem.reads)
    frame_plan, view_plan = wanted
    assert view_plan.view_px == ZOOM_PX
    # The footprint's plan with the box added: the worker fetches both.
    assert view_plan.camera == frame_plan.camera
    assert view_plan.geoid_corrected_alt_m == frame_plan.geoid_corrected_alt_m


def test_once_the_worker_has_run_the_zoom_box_it_misses_nothing(app, qtbot, tmp_path, dem):
    view, wanted = _footprint_fetched(qtbot, tmp_path, dem)
    view.update_zoom_fov_box(ZOOM)
    view_plan = wanted[-1]

    assert fetch_footprint_terrain(view_plan, dem) is True    # the worker
    downloaded = set(dem.cached)
    dem.reads = []
    view.refresh_terrain_projection()                         # its arrival

    assert wanted == [wanted[0], view_plan]                   # not asked again
    assert {point for point, _offline in dem.reads} <= downloaded
    # The box drawn is the view's projection, refined onto the slope.
    online = project_view(view_plan, _Dem(), offline_only=False)
    assert view.zoom_fov_box.polygon().toList() == [
        view.lat_lon_to_scene(lat, lon) for lat, lon in online.points]


def test_the_zoom_box_request_can_be_repeated_once_connected(app, qtbot, tmp_path, dem):
    view, wanted = _footprint_fetched(qtbot, tmp_path, dem)
    view.update_zoom_fov_box(ZOOM)

    view.request_missing_terrain()

    assert wanted[-1] is wanted[-2] and wanted[-1].view_px == ZOOM_PX
