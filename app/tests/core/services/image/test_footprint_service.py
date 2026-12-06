"""FootprintService: the GPS map's footprint, shared with the terrain prefetch.

The map projects the footprint on the UI thread with cache-only DEM reads;
the prefetch runs the same projection on a worker with downloads allowed.
What matters:

* the worker downloads exactly the points the map reads once the data is
  cached - every edge point and every refinement step, not a short list
  kept beside the map's sampling;
* nothing the projection derives from the DEM (the start altitude, the
  sample spacing, the refined points) is left for either side to derive
  differently;
* a cache-only projection that missed says so, which is what the map asks
  the prefetch to fill; one that did not, does not;
* the zoom box is part of the plan when the map draws one, so the worker
  downloads its points too;
* the aircraft's height is AOI geolocation's: the flight anchor as is,
  otherwise MSL less the geoid cross-checked against the relief, never the
  raw MSL figure;
* a plan is immutable plain data, fit to cross to the worker.
"""

import dataclasses
import math
from types import SimpleNamespace

import pytest

from core.services.image import FootprintService
from core.services.image.FootprintService import (
    CameraAltitude,
    FootprintCamera,
    FootprintPlan,
    camera_altitude,
    edge_pixels,
    fetch_footprint_terrain,
    project_frame,
    project_view,
    refine_points,
    start_agl,
)


class _Dem:
    """A sloping DEM behind a point cache.

    Elevation rises 0.5 m per metre northward and falls 0.25 m per metre
    eastward from 300 m at the aircraft - relief enough that refinement
    moves every edge point. Cache-only reads answer only for points already
    read online; online reads always answer (unless ``offline``). Every read
    is recorded with its offline flag.
    """

    enabled = True

    def __init__(self, cached=(), offline=False, resolution_m=30.0):
        self.cached = set(cached)
        self.offline = offline
        self.resolution_m = resolution_m
        self.reads = []

    @staticmethod
    def elevation(lat, lon):
        north_m = (lat - 30.0) * 111_320.0
        east_m = (lon + 97.0) * 111_320.0 * math.cos(math.radians(30.0))
        return 300.0 + 0.5 * north_m - 0.25 * east_m

    def get_elevation(self, lat, lon, offline_only=False):
        self.reads.append(((lat, lon), offline_only))
        if (lat, lon) in self.cached or (not offline_only and not self.offline):
            self.cached.add((lat, lon))
            return SimpleNamespace(source='terrain', elevation_m=self.elevation(lat, lon),
                                   resolution_m=self.resolution_m)
        return SimpleNamespace(source='none', elevation_m=None, resolution_m=None)

    def points_read(self, offline_only=None):
        return {point for point, flag in self.reads
                if offline_only is None or flag == offline_only}


def _camera(**overrides):
    values = dict(lat=30.0, lon=-97.0, width=4000, height=3000, focal_mm=8.8,
                  sensor_w_mm=13.2, sensor_h_mm=8.8, pitch_deg=-90.0, yaw_deg=30.0)
    values.update(overrides)
    return FootprintCamera(**values)


def _plan(camera=None, reported_agl_m=120.0, absolute_alt_m=420.0, geoid_corrected_alt_m=420.0,
          anchor_elevation_m=None, view_px=None, altitude_is_ato=True):
    """120 m over the DEM's 300 m beneath the aircraft: 420 m, by every chain."""
    return FootprintPlan(image_path='/x/a.jpg', camera=camera or _camera(),
                         reported_agl_m=reported_agl_m, absolute_alt_m=absolute_alt_m,
                         geoid_corrected_alt_m=geoid_corrected_alt_m,
                         anchor_elevation_m=anchor_elevation_m, view_px=view_px,
                         altitude_is_ato=altitude_is_ato)


#: The middle of the frame, a quarter of it each way.
VIEW_PX = ((1000.0, 750.0), (3000.0, 750.0), (3000.0, 2250.0), (1000.0, 2250.0))


# --------------------------------------------------------------------------- #
#  Edge sampling                                                               #
# --------------------------------------------------------------------------- #

def test_edge_pixels_trace_all_four_edges_at_the_ground_spacing():
    corners = [(0, 0), (4000, 0), (4000, 3000), (0, 3000)]

    pixels = edge_pixels(corners, gsd_m=0.1, spacing_m=38.0)   # a step of 380 px

    # 10 steps along each 4000 px edge, 7 along each 3000 px edge.
    assert len(pixels) == 10 + 7 + 10 + 7
    for corner in corners:
        assert corner in pixels
    assert pixels[0] == (0, 0)


def test_edge_pixels_never_step_below_a_pixel():
    corners = [(0, 0), (10, 0), (10, 5), (0, 5)]

    assert len(edge_pixels(corners, gsd_m=100.0)) == 30
    assert len(edge_pixels(corners, gsd_m=0.0)) == 30


def test_the_map_samples_through_the_shared_edge_sampler():
    """The map's own sampler is the service's, not a second copy of it."""
    from core.views.images.viewer.widgets.GPSMapView import GPSMapView

    corners = [(0, 0), (4000, 0), (4000, 3000), (0, 3000)]
    assert (GPSMapView._generate_edge_pixels(None, corners, 0.05, 38.0)
            == edge_pixels(corners, 0.05, 38.0))


# --------------------------------------------------------------------------- #
#  Projection                                                                  #
# --------------------------------------------------------------------------- #

def test_over_flat_ground_the_footprint_is_the_raycast():
    plan = _plan()

    projection = project_frame(plan, terrain_service=None)

    camera = plan.camera
    assert projection.complete
    assert projection.start_agl_m == 120.0
    assert projection.points == [camera.ground_position(u, v, 120.0)
                                 for u, v in projection.pixels]


def test_samples_are_spaced_from_the_camera_not_the_viewers_gsd():
    """The worker cannot compute the viewer's average GSD (it reads the DEM
    through the UI thread's terrain service), so the spacing comes from the
    camera and the start altitude - which both sides know."""
    plan = _plan()

    projection = project_frame(plan, terrain_service=None)

    gsd_m = plan.camera.nadir_gsd_m(120.0)
    assert gsd_m == pytest.approx(120.0 * 13.2 / (8.8 * 4000))
    corners = [(0, 0), (4000, 0), (4000, 3000), (0, 3000)]
    assert projection.pixels == edge_pixels(corners, gsd_m, 38.0)


def test_cache_only_reads_that_miss_leave_the_projection_incomplete():
    dem = _Dem()

    projection = project_frame(_plan(), dem, offline_only=True)

    assert not projection.complete
    assert dem.points_read(offline_only=False) == set()
    # Every point stays where the flat raycast put it.
    assert projection.points == project_frame(_plan(), None).points


def test_the_worker_downloads_exactly_what_the_map_reads_afterwards():
    """The point of sharing the projection: once the worker has run the
    plan, the map's cache-only projection misses nothing."""
    dem = _Dem()
    plan = _plan()
    assert not project_frame(plan, dem, offline_only=True).complete

    assert fetch_footprint_terrain(plan, dem) is True
    downloaded = set(dem.cached)

    dem.reads = []
    redrawn = project_frame(plan, dem, offline_only=True)

    assert redrawn.complete
    assert dem.points_read() <= downloaded
    # And it draws what the worker computed, refined onto the slope.
    online = project_frame(plan, _Dem(), offline_only=False)
    assert redrawn.points == online.points
    assert redrawn.points != project_frame(plan, None).points
    assert redrawn.resolution_m == 30.0


def test_every_edge_point_and_refinement_step_is_fetched():
    """The old prefetch covered six points; the footprint reads dozens."""
    dem = _Dem()
    plan = _plan()

    fetch_footprint_terrain(plan, dem)

    projection = project_frame(plan, dem, offline_only=True)
    # More than one read per edge point: refinement steps are included.
    assert len(dem.cached) > len(projection.pixels) > 6


def test_a_second_fetch_downloads_nothing():
    dem = _Dem()
    plan = _plan()
    fetch_footprint_terrain(plan, dem)
    dem.reads = []

    assert fetch_footprint_terrain(plan, dem) is False
    assert dem.points_read(offline_only=False) == set()


def test_nothing_downloadable_reports_nothing_downloaded():
    """Offline, or outside every source's coverage: the worker says so, and
    the map is not redrawn for nothing."""
    dem = _Dem(offline=True)

    assert fetch_footprint_terrain(_plan(), dem) is False


def test_without_an_msl_figure_the_relief_beneath_the_aircraft_is_used():
    """AOI geolocation's last chain: the DEM beneath the aircraft plus the
    altitude. Here that is the 420 m the MSL figure says, so the boxes agree."""
    no_msl = _plan(absolute_alt_m=None, geoid_corrected_alt_m=None)

    assert (project_frame(no_msl, _Dem(), offline_only=False).points
            == project_frame(_plan(), _Dem(), offline_only=False).points)


def test_without_an_msl_figure_a_missing_dem_beneath_is_asked_for():
    dem = _Dem()

    projection = project_frame(_plan(absolute_alt_m=None, geoid_corrected_alt_m=None),
                               dem, offline_only=True)

    assert not projection.complete
    # Only the point beneath the aircraft: without it there is no height to
    # refine from, and the worker fetches it before refining.
    assert dem.points_read() == {(30.0, -97.0)}
    assert projection.points == project_frame(_plan(), None).points


def test_terrain_switched_off_reads_nothing():
    dem = _Dem()
    dem.enabled = False

    projection = project_frame(_plan(), dem, offline_only=True)

    assert projection.complete
    assert dem.reads == []


def test_a_ray_above_the_horizon_has_no_footprint():
    plan = _plan(camera=_camera(pitch_deg=0.0))

    projection = project_frame(plan, None)

    assert projection.points is None


# --------------------------------------------------------------------------- #
#  The start altitude                                                          #
# --------------------------------------------------------------------------- #

def test_a_near_zero_relative_altitude_starts_from_the_dem():
    """The estimate_aoi_gps special case: RelativeAltitude ~0 beside a real
    MSL figure means the takeoff reference was lost, not that the aircraft
    is on the ground."""
    dem = _Dem(cached={(30.0, -97.0)})
    plan = _plan(reported_agl_m=2.0, absolute_alt_m=500.0, geoid_corrected_alt_m=480.0)

    agl, terrain_elevation, complete = start_agl(plan, dem, offline_only=True)

    assert (agl, terrain_elevation, complete) == (180.0, 300.0, True)


def test_the_low_altitude_case_is_aoi_geolocations_rule():
    """The box starts where the AOI markers were placed from: the same
    AOIService.rescued_agl, not a copy of its thresholds."""
    from core.services.image.AOIService import AOIService
    dem = _Dem(cached={(30.0, -97.0)})
    for ato in (2.0, 9.9, 10.0):
        plan = _plan(reported_agl_m=ato, absolute_alt_m=500.0, geoid_corrected_alt_m=480.0)

        agl, _terrain, _complete = start_agl(plan, dem, offline_only=True)

        rescued = AOIService.rescued_agl(ato, 500.0, 480.0, 300.0)
        assert agl == (rescued if rescued is not None else ato)


def test_an_override_is_never_rescued():
    """The operator's altitude is the height above the ground flown over,
    however low: AOI geolocation keeps it, so the box keeps it too."""
    dem = _Dem(cached={(30.0, -97.0)})
    plan = _plan(reported_agl_m=2.0, absolute_alt_m=500.0, geoid_corrected_alt_m=480.0,
                 altitude_is_ato=False)

    assert start_agl(plan, dem, offline_only=True) == (2.0, None, True)
    assert dem.reads == []


def test_the_low_altitude_case_never_differences_the_raw_msl_figure():
    """Without the geoid, estimate_aoi_gps keeps the reported altitude:
    GPS altitude's datum is unknown, and treating it as orthometric lifts
    the aircraft by tens of metres."""
    dem = _Dem(cached={(30.0, -97.0)})
    plan = _plan(reported_agl_m=2.0, absolute_alt_m=500.0, geoid_corrected_alt_m=None)

    assert start_agl(plan, dem, offline_only=True) == (2.0, None, True)
    assert dem.reads == []


def test_the_low_altitude_case_waits_for_the_dem_like_everything_else():
    dem = _Dem()
    plan = _plan(reported_agl_m=2.0, absolute_alt_m=500.0, geoid_corrected_alt_m=480.0)

    agl, terrain_elevation, complete = start_agl(plan, dem, offline_only=True)

    assert (agl, terrain_elevation, complete) == (2.0, None, False)
    # The worker resolves it, so the map's redraw starts where it did.
    assert fetch_footprint_terrain(plan, dem) is True
    assert start_agl(plan, dem, offline_only=True) == (180.0, 300.0, True)


def test_an_ordinary_altitude_does_not_read_the_dem_to_start():
    dem = _Dem()

    agl, terrain_elevation, complete = start_agl(_plan(), dem, offline_only=True)

    assert (agl, terrain_elevation, complete) == (120.0, None, True)
    assert dem.reads == []


def test_no_altitude_at_all_starts_from_a_metre():
    agl, _terrain, _complete = start_agl(
        _plan(reported_agl_m=0.0, absolute_alt_m=None, geoid_corrected_alt_m=None),
        None, offline_only=True)

    assert agl == 1.0


# --------------------------------------------------------------------------- #
#  The aircraft's height: AOI geolocation's model                              #
# --------------------------------------------------------------------------- #

class TestCameraAltitude:
    """Per point, against a DEM of 300 m there, from 120 m over 300 m."""

    def test_an_anchored_elevation_is_used_as_is(self):
        # 50 m from the relief estimate: real takeoff-to-nadir relief, which
        # a cross-check would wrongly reject.
        assert CameraAltitude(470.0, True, 120.0).effective_agl(300.0) == 170.0

    def test_an_msl_figure_that_agrees_with_the_relief_is_trusted(self):
        assert CameraAltitude(425.0, False, 120.0, 300.0).effective_agl(300.0) == 125.0

    def test_an_msl_figure_off_by_a_datum_gives_way_to_the_relief(self):
        # The Georgetown flight: orthometric EXIF altitude corrected for the
        # geoid again read ~27 m high.
        assert CameraAltitude(447.0, False, 120.0, 300.0).effective_agl(300.0) == 120.0

    def test_the_relief_follows_the_ground_away_from_the_aircraft(self):
        assert CameraAltitude(None, False, 120.0, 300.0).effective_agl(280.0) == 140.0

    def test_without_the_dem_beneath_the_altitude_is_the_check(self):
        assert CameraAltitude(447.0, False, 120.0).effective_agl(300.0) == 120.0

    def test_never_below_a_metre(self):
        assert CameraAltitude(250.0, True, 120.0).effective_agl(300.0) == 1.0


def test_the_flight_anchor_needs_nothing_beneath_the_aircraft():
    dem = _Dem()

    altitude, complete = camera_altitude(_plan(anchor_elevation_m=350.0), 120.0, dem, offline_only=True)

    assert (altitude.elevation_m, altitude.anchored, complete) == (470.0, True, True)
    assert dem.reads == []


def test_an_anchored_low_ato_is_not_rescued():
    """A launch from a ridge at 495 m, 5 m above it over ground at 300 m.

    The low-altitude case replaced the 5 m with the MSL-derived 200 m above
    the ground, and the anchor was then added to that: the camera at 695 m,
    the relief counted twice. As in AOI geolocation (and its inverse), an
    anchored frame is at anchor + ATO, and the rays start 200 m up.
    """
    plan = _plan(reported_agl_m=5.0, absolute_alt_m=527.0, geoid_corrected_alt_m=500.0,
                 anchor_elevation_m=495.0)
    dem = _Dem(cached={(30.0, -97.0)})

    agl, terrain, complete = start_agl(plan, dem, offline_only=True)
    altitude, _complete = camera_altitude(plan, agl, dem, offline_only=True)

    assert (agl, terrain, complete) == (200.0, 300.0, True)
    assert (altitude.elevation_m, altitude.anchored) == (500.0, True)


@pytest.mark.parametrize("ato", [0.0, -1.0])
def test_a_rescued_altitude_is_never_anchored(ato):
    """With no ATO there is nothing to add the anchor to: the low-altitude
    case answers, and its height above the terrain is not anchored."""
    plan = _plan(reported_agl_m=ato, absolute_alt_m=527.0, geoid_corrected_alt_m=500.0,
                 anchor_elevation_m=495.0)
    dem = _Dem(cached={(30.0, -97.0)})

    agl, _terrain, _complete = start_agl(plan, dem, offline_only=True)
    altitude, _complete = camera_altitude(plan, agl, dem, offline_only=True)

    assert agl == 200.0
    assert (altitude.elevation_m, altitude.anchored) == (500.0, False)


def test_an_anchored_frame_is_sampled_for_its_height_above_the_ground():
    """30 m above a launch point 170 m over the ground flown: 200 m up.

    The edge samples are spaced by the ground size of a pixel at the start
    altitude. Started from the ATO, they were spaced for 30 m - nearly 7x
    too far apart over this ground - and the box traced little of its
    relief. They are now spaced as for any frame 200 m up.
    """
    anchored_plan = _plan(reported_agl_m=30.0, anchor_elevation_m=470.0)
    unanchored_plan = _plan(reported_agl_m=200.0, geoid_corrected_alt_m=500.0)

    anchored_frame = project_frame(anchored_plan, _Dem(), offline_only=False)
    unanchored_frame = project_frame(unanchored_plan, _Dem(), offline_only=False)

    assert anchored_frame.start_agl_m == 200.0
    assert anchored_frame.pixels == unanchored_frame.pixels
    assert len(anchored_frame.pixels) > len(project_frame(anchored_plan, None).pixels)


def test_an_anchored_footprint_is_refined_from_the_anchor():
    dem = _Dem()
    plan = _plan(anchor_elevation_m=350.0)                # 470 m: 50 m over the relief

    projection = project_frame(plan, dem, offline_only=False)

    # Cast from 170 m - the anchored height above the 300 m beneath - and
    # refined from the anchored 470 m.
    assert projection.start_agl_m == 170.0
    pixels = FootprintService.edge_pixels(plan.frame_px(), plan.camera.nadir_gsd_m(170.0), plan.spacing_m)
    start = [plan.camera.ground_position(u, v, 170.0) for u, v in pixels]
    expected, _resolution, _complete = refine_points(
        plan.camera, pixels, start, CameraAltitude(470.0, True, 170.0), _Dem(), False)
    assert projection.points == expected
    # Unanchored, the same 470 m disagrees with the relief and is rejected.
    unanchored = project_frame(_plan(geoid_corrected_alt_m=470.0), _Dem(), offline_only=False)
    assert projection.points != unanchored.points


def test_an_msl_figure_off_by_a_datum_does_not_lift_the_footprint():
    """60 m high: past the cross-check's tolerance (15% of the relief AGL,
    at least 8 m) at every point of this footprint, so every point takes
    the relief. A smaller error is accepted where it is within tolerance,
    exactly as in AOI geolocation."""
    assert (project_frame(_plan(geoid_corrected_alt_m=480.0), _Dem(), offline_only=False).points
            == project_frame(_plan(), _Dem(), offline_only=False).points)


# --------------------------------------------------------------------------- #
#  The view: the map's zoom box                                                #
# --------------------------------------------------------------------------- #

def test_a_plan_without_a_view_projects_no_view():
    assert project_view(_plan(), _Dem()) is None


def test_the_view_is_traced_like_the_frame():
    plan = _plan(view_px=VIEW_PX)

    view = project_view(plan, None)
    frame = project_frame(plan, None)

    assert view.start_agl_m == frame.start_agl_m
    assert view.pixels == edge_pixels(list(VIEW_PX), plan.camera.nadir_gsd_m(120.0), 38.0)
    assert view.points == [plan.camera.ground_position(u, v, 120.0) for u, v in view.pixels]


def test_a_view_does_not_change_the_frame():
    assert (project_frame(_plan(view_px=VIEW_PX), _Dem(), offline_only=False).points
            == project_frame(_plan(), _Dem(), offline_only=False).points)


def test_the_frame_alone_does_not_fetch_the_views_points():
    """Why the view is in the plan: its points are not the frame's."""
    dem = _Dem()
    fetch_footprint_terrain(_plan(), dem)

    assert not project_view(_plan(view_px=VIEW_PX), dem, offline_only=True).complete


def test_the_worker_downloads_exactly_what_the_view_reads_afterwards():
    dem = _Dem()
    plan = _plan(view_px=VIEW_PX)
    assert not project_view(plan, dem, offline_only=True).complete

    assert fetch_footprint_terrain(plan, dem) is True
    downloaded = set(dem.cached)
    dem.reads = []
    redrawn = project_view(plan, dem, offline_only=True)

    assert redrawn.complete
    assert dem.points_read() <= downloaded
    assert redrawn.points == project_view(plan, _Dem(), offline_only=False).points
    assert project_frame(plan, dem, offline_only=True).complete


# --------------------------------------------------------------------------- #
#  Plumbing                                                                    #
# --------------------------------------------------------------------------- #

def test_a_plan_is_immutable_data():
    plan = _plan()

    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.reported_agl_m = 50.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.camera.yaw_deg = 0.0


class TestCameraFromMetadata:

    class _Metadata:
        def __init__(self, yaw=45.0, roll=0.0, pitch=-60.0, intrinsics=True):
            self._yaw, self._roll, self._pitch = yaw, roll, pitch
            self._intrinsics = intrinsics

        def get_image_size(self):
            return 4000, 3000

        def get_camera_intrinsics(self):
            if not self._intrinsics:
                return None
            return {'focal_length_mm': 8.8, 'sensor_width_mm': 13.2, 'sensor_height_mm': 8.8}

        def get_camera_pitch(self):
            return self._pitch

        def get_camera_yaw(self):
            return self._yaw

        def get_gimbal_roll(self):
            return self._roll

        def get_roll_axis_azimuth(self):
            return 90.0

    def test_it_reads_the_frames_pose(self):
        camera = FootprintCamera.from_image_service(self._Metadata(), 30.0, -97.0, bearing=10.0)

        assert (camera.width, camera.height, camera.pitch_deg, camera.yaw_deg) == (4000, 3000, -60.0, 45.0)
        assert (camera.cx, camera.cy) == (2000.0, 1500.0)
        assert camera.roll_axis_deg is None

    def test_without_a_camera_yaw_the_maps_bearing_is_used(self):
        camera = FootprintCamera.from_image_service(self._Metadata(yaw=None), 30.0, -97.0, bearing=10.0)

        assert camera.yaw_deg == 10.0

    def test_without_a_pitch_the_camera_looks_straight_down(self):
        camera = FootprintCamera.from_image_service(self._Metadata(pitch=None), 30.0, -97.0, bearing=0.0)

        assert camera.pitch_deg == -90.0

    def test_a_roll_axis_is_read_only_with_a_roll(self):
        camera = FootprintCamera.from_image_service(self._Metadata(roll=22.5), 30.0, -97.0, bearing=0.0)

        assert (camera.roll_deg, camera.roll_axis_deg) == (22.5, 90.0)

    def test_the_inverted_gimbal_flag_is_not_a_roll(self):
        camera = FootprintCamera.from_image_service(self._Metadata(roll=180.0), 30.0, -97.0, bearing=0.0)

        assert (camera.roll_deg, camera.roll_axis_deg) == (0.0, None)

    def test_no_intrinsics_no_camera(self):
        assert FootprintCamera.from_image_service(
            self._Metadata(intrinsics=False), 30.0, -97.0, bearing=0.0) is None


def test_the_module_exposes_one_spacing():
    assert FootprintService.FOOTPRINT_SAMPLE_SPACING_M == 38.0
    assert _plan().spacing_m == FootprintService.FOOTPRINT_SAMPLE_SPACING_M
