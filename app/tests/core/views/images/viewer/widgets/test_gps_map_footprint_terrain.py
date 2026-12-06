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
from PySide6.QtWidgets import QApplication

import core.views.images.viewer.widgets.GPSMapView as gmv
from core.services.image.FootprintService import (
    FootprintPlan, fetch_footprint_terrain, project_frame)

from ._map_view_helpers import LAT0, flight, make_view


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


class _Metadata:
    """A nadir frame 120 m up, 420 m MSL; images ending B.JPG have no camera."""

    def __init__(self, path, mask_path=None, calculated_bearing=None, **kwargs):
        self.path = path
        self.calculated_bearing = calculated_bearing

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

    def get_geoid_undulation(self, lat, lon, offline_only=False):
        return -25.0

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
    assert plan.drone_elevation_m == 445.0
    # Every read the map made was cache-only.
    assert all(offline for _point, offline in dem.reads)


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


def test_with_terrain_off_nothing_is_read_or_asked_for(app, qtbot, tmp_path, dem, monkeypatch):
    view, wanted = _view(qtbot, tmp_path)
    monkeypatch.setattr(view, '_use_terrain_enabled', lambda: False)

    view.set_current_image(0)

    assert wanted == []
    assert dem.reads == []
    assert view._fov_cache['drone_absolute_elev'] is None


def test_the_zoom_box_refines_with_the_footprints_own_refinement(app, qtbot, tmp_path, dem):
    """The zoom box no longer carries a copy of the refinement loop."""
    from PySide6.QtCore import QRectF

    view, wanted = _view(qtbot, tmp_path)
    view.set_current_image(0)
    fetch_footprint_terrain(wanted[0], dem)
    view.refresh_terrain_projection()
    dem.reads = []

    view.update_zoom_fov_box(QRectF(1000.0, 800.0, 1500.0, 1000.0))

    assert view.zoom_fov_box is not None
    # Cache-only, every read: it runs on every pan and zoom.
    assert dem.reads and all(offline for _point, offline in dem.reads)
    # Within the footprint (180 x 135 m here), so on the tiles the
    # footprint's own prefetch fetched.
    lats = [lat for (lat, _lon), _offline in dem.reads]
    assert max(abs(lat - view.gps_data[0]['latitude']) for lat in lats) * 111_320.0 < 60.0
