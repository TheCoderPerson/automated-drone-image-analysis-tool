"""FootprintService - where an image frame's edges meet the ground.

The GPS map draws an image's footprint by casting rays through points along
the frame's edges and refining each against the DEM. It does that on the UI
thread, so its DEM reads are cache-only; on a first visit to an area they
miss and the footprint is drawn over flat ground. The terrain prefetch
downloads what was missed on a worker thread, and the map redraws when it
lands.

Both halves run the projection here, from the same :class:`FootprintPlan`.
The points the worker downloads are therefore the points the map reads when
it redraws, by construction. Before this, the prefetch kept its own short
list of points (beneath the aircraft, the centre and the corners) while the
map sampled every edge, and the two had nothing to keep them in step.

What makes that hold:

* the plan is everything the projection needs except the DEM, gathered on
  the UI thread where the map's inputs (its bearing, the operator's
  override, the geoid) are known. It is immutable plain data, so it can
  cross to the worker;
* every input the projection derives *from* the DEM - the start altitude,
  the sample spacing, the refined points - is derived here, from the plan
  and the DEM alone. The worker, reading online, therefore reaches the
  values the map reaches once the data is cached;
* nothing here touches PROJ or the geoid. The caller's terrain service is
  the only I/O, so a worker passes its own geoid-free instance
  (``TerrainService(enable_geoid=False)``; PROJ state is thread-affine).

The zoom box (the part of the frame on screen) is the plan's optional
*view*: the map adds the visible rectangle to the plan when it draws the
box, and asks for that plan when the box missed, so the worker downloads
the box's points as well as the frame's.

The aircraft's height is AOI geolocation's
(``AOIService._calculate_with_terrain``), so the box and the AOI markers
agree: the flight anchor first, used as is (anchor + ATO, datum-free) and
never added to the low-RelativeAltitude case's MSL-derived height;
otherwise the MSL figure less the geoid, cross-checked at every point
against the relief beneath the aircraft, because GPS altitude's datum is
unverified per airframe (CLAUDE.md 2.11); otherwise that relief alone.
"""

import math
from dataclasses import dataclass
from types import SimpleNamespace
from typing import List, Optional, Tuple

from core.services.LoggerService import LoggerService

#: Ground spacing of the footprint's edge samples, in metres: one DEM post at
#: TerrainService's default zoom.
FOOTPRINT_SAMPLE_SPACING_M = 38.0

#: Raycast-and-resample passes per edge point, and the movement below which
#: a point has converged - AOI geolocation's convergence rule.
REFINE_ITERATIONS = 3
REFINE_TOLERANCE_M = 1.0

_METRES_PER_DEGREE_LAT = 111320.0

# The ``self`` AOIService._select_effective_agl reads: only ``.logger``.
# None keeps its divergence note out of the log - it would be written once
# per edge point on every pan of the map.
_QUIET_SELECTION = SimpleNamespace(logger=None)


@dataclass(frozen=True)
class FootprintCamera:
    """Pose and intrinsics of one frame: enough to cast a ray, no terrain."""

    lat: float
    lon: float
    width: int
    height: int
    focal_mm: float
    sensor_w_mm: float
    sensor_h_mm: float
    pitch_deg: float
    yaw_deg: float
    roll_deg: float = 0.0
    #: Azimuth of the axis ``roll_deg`` rotates about; None = the yaw axis.
    roll_axis_deg: Optional[float] = None

    @property
    def cx(self) -> float:
        return self.width / 2.0

    @property
    def cy(self) -> float:
        return self.height / 2.0

    @classmethod
    def from_image_service(cls, image_service, lat, lon, bearing):
        """Read a frame's camera from its metadata, the way the map does.

        Args:
            image_service: The image's ImageService (metadata only).
            lat, lon: Where the map places the image.
            bearing: The map's bearing for the image, used when the metadata
                has no camera yaw.

        Returns:
            FootprintCamera or None: None without a size or intrinsics.
        """
        width, height = image_service.get_image_size()
        intrinsics = image_service.get_camera_intrinsics()
        if not (width and height and intrinsics):
            return None
        pitch = image_service.get_camera_pitch()
        if pitch is None:
            pitch = -90.0  # assume nadir
        yaw = image_service.get_camera_yaw()
        if yaw is None:
            yaw = bearing
        # Gimbal roll for fixed-wing rigs (WALDO +/-22.5 deg). The DJI
        # "inverted gimbal" pattern (>90 deg) is skipped: get_camera_yaw has
        # already compensated it by turning yaw through 180 deg.
        roll = image_service.get_gimbal_roll() or 0.0
        if abs(roll) > 90.0:
            roll = 0.0
        # WALDO v6+ states roll about the FLIGHT axis, not the camera's yaw
        # axis; rolling about the wrong one mirrors the footprint across the
        # track (as in AOIService).
        roll_axis = image_service.get_roll_axis_azimuth() if roll else None
        return cls(
            lat=float(lat), lon=float(lon), width=int(width), height=int(height),
            focal_mm=float(intrinsics['focal_length_mm']),
            sensor_w_mm=float(intrinsics['sensor_width_mm']),
            sensor_h_mm=float(intrinsics['sensor_height_mm']),
            pitch_deg=float(pitch), yaw_deg=float(yaw or 0.0),
            roll_deg=float(roll), roll_axis_deg=roll_axis,
        )

    def ground_position(self, u, v, agl_m) -> Optional[Tuple[float, float]]:
        """Where the ray through pixel (u, v) meets ground ``agl_m`` below.

        Returns:
            (lat, lon), or None for a ray that meets no ground.
        """
        # Lazy: AOIService imports ImageService, which imports this module's
        # callers.
        from core.services.image.AOIService import AOIService
        return AOIService._calculate_ground_position(
            self.lat, self.lon, u, v, self.cx, self.cy,
            self.width, self.height, self.focal_mm, self.sensor_w_mm, self.sensor_h_mm,
            agl_m, self.pitch_deg, self.yaw_deg, self.roll_deg,
            roll_axis_azimuth_deg=self.roll_axis_deg,
        )

    def nadir_gsd_m(self, agl_m) -> float:
        """Ground size of one pixel looking straight down from ``agl_m``.

        The footprint's sample spacing in pixels. Computed from the camera
        and the start altitude alone - not the viewer's average GSD, which
        reads the DEM through the UI thread's own terrain service - so the
        worker spaces its samples exactly as the map will.
        """
        if not (agl_m and agl_m > 0 and self.focal_mm > 0 and self.width > 0):
            return 0.0
        return agl_m * self.sensor_w_mm / (self.focal_mm * self.width)


@dataclass(frozen=True)
class FootprintPlan:
    """Everything a footprint projection needs except the DEM.

    Built on the UI thread by the map; read on the map's thread and on the
    prefetch worker alike.
    """

    image_path: str
    camera: FootprintCamera
    #: The operator's (or the per-image) override, else the image's own
    #: takeoff-relative altitude; 0 when there is none.
    reported_agl_m: float
    #: The image's MSL figure, or None.
    absolute_alt_m: Optional[float]
    #: The MSL figure less the geoid undulation, or None when either is
    #: unknown or the terrain is not used. GPS altitude's datum is
    #: unverified per airframe, so this is only ever used cross-checked.
    geoid_corrected_alt_m: Optional[float] = None
    #: The takeoff elevation of the image's flight
    #: (:mod:`AltitudeAnchorService`), or None. With it, and an ATO to add,
    #: the aircraft's elevation is anchor + ATO, and is not cross-checked.
    #: Left None for an altitude that is not ATO (an override, a geotag AGL).
    anchor_elevation_m: Optional[float] = None
    spacing_m: float = FOOTPRINT_SAMPLE_SPACING_M
    #: The part of the frame on screen - the map's zoom box - as four pixel
    #: corners (top-left, top-right, bottom-right, bottom-left), or None.
    view_px: Optional[Tuple[Tuple[float, float], ...]] = None
    #: Whether :attr:`reported_agl_m` is the image's own takeoff-relative
    #: altitude. False for an override or a geotag AGL - height above the
    #: ground flown over - which the low-ATO rescue never replaces.
    altitude_is_ato: bool = True

    def frame_px(self):
        """The whole frame's four pixel corners, in :attr:`view_px` order."""
        width, height = self.camera.width, self.camera.height
        return [(0, 0), (width, 0), (width, height), (0, height)]


@dataclass
class FootprintProjection:
    """One projection of a plan's frame edges onto the ground."""

    #: The edge pixels, clockwise from the top-left corner.
    pixels: List[Tuple[float, float]]
    #: Their ground positions, or None when a ray meets no ground.
    points: Optional[List[Tuple[float, float]]]
    #: The altitude the rays were first cast from.
    start_agl_m: float
    #: The DEM elevation beneath the aircraft, when it set the start altitude.
    terrain_elevation_m: Optional[float]
    #: The DEM resolution last reported, else the plan's spacing.
    resolution_m: float
    #: Every DEM read the projection made was answered. False is what the
    #: map asks the prefetch to fill.
    complete: bool


@dataclass(frozen=True)
class CameraAltitude:
    """The aircraft's height, as AOI geolocation models it for refinement."""

    #: The aircraft's elevation on the DEM's datum, or None.
    elevation_m: Optional[float]
    #: ``elevation_m`` is the flight anchor's: used as is, not cross-checked.
    anchored: bool
    #: The altitude the rays were first cast from (AOI's reported AGL, after
    #: its low-altitude case).
    agl_m: float
    #: The DEM beneath the aircraft, or None.
    beneath_m: Optional[float] = None

    def effective_agl(self, terrain_elevation_m):
        """The aircraft's height above ground at ``terrain_elevation_m``.

        AOIService._calculate_with_terrain's choice, made by its own
        selection: anchored, the anchored elevation's difference; otherwise
        that difference only where it agrees with the relief estimate (the
        altitude plus the fall from beneath the aircraft), which a constant
        datum offset cannot reach.
        """
        agl_abs = (self.elevation_m - terrain_elevation_m
                   if self.elevation_m is not None else None)
        if self.anchored and agl_abs is not None:
            return max(1.0, agl_abs)
        if self.beneath_m is not None:
            agl_rel = self.agl_m + (self.beneath_m - terrain_elevation_m)
        elif self.agl_m and self.agl_m > 0:
            agl_rel = self.agl_m
        else:
            agl_rel = None
        # Lazy: AOIService imports ImageService, which imports this module's
        # callers.
        from core.services.image.AOIService import AOIService
        return max(1.0, AOIService._select_effective_agl(
            _QUIET_SELECTION, agl_abs, agl_rel, self.agl_m, None, None, terrain_elevation_m))


def _answered(result) -> bool:
    return (result is not None and result.source == 'terrain'
            and result.elevation_m is not None)


def _terrain_on(terrain_service) -> bool:
    return terrain_service is not None and bool(getattr(terrain_service, 'enabled', False))


def _aoi_service():
    """AOIService, imported lazily: it imports ImageService, which imports
    this module's callers."""
    from core.services.image.AOIService import AOIService
    return AOIService


def edge_pixels(corners_px, gsd_m, spacing_m=FOOTPRINT_SAMPLE_SPACING_M):
    """Pixel positions along a quadrilateral's edges, ``spacing_m`` apart on the ground.

    Args:
        corners_px: Four (x, y) corners in order: top-left, top-right,
            bottom-right, bottom-left.
        gsd_m: Ground size of a pixel, metres.
        spacing_m: Ground spacing wanted between samples, metres.

    Returns:
        list: (x, y) pixels tracing all four edges, each corner once.
    """
    step_px = max(1.0, spacing_m / gsd_m) if gsd_m > 0 else 1.0
    pixels = []
    for i in range(4):
        x0, y0 = corners_px[i]
        x1, y1 = corners_px[(i + 1) % 4]
        dx, dy = x1 - x0, y1 - y0
        edge_len = math.sqrt(dx * dx + dy * dy)
        num_steps = max(1, int(edge_len / step_px))
        for s in range(num_steps):
            t = s / num_steps
            pixels.append((x0 + t * dx, y0 + t * dy))
    return pixels


def anchored(plan) -> bool:
    """Whether the frame's camera sits at the flight anchor plus its ATO.

    Only with an ATO to add: a frame without one has no takeoff-relative
    height, and estimate_aoi_gps does not anchor it either.
    """
    return plan.anchor_elevation_m is not None and plan.reported_agl_m > 0


def start_agl(plan, terrain_service, offline_only):
    """The altitude the frame's rays are first cast from.

    It also spaces the edge samples (:func:`edge_pixels`), so it should be
    the aircraft's height above the ground, not above the takeoff point.

    * An anchored frame (:func:`anchored`): anchor + ATO less the DEM
      beneath the aircraft - a difference of DEM elevations, so no datum
      enters it. Sized from the ATO instead, a launch from high ground at
      5 m ATO over a valley 200 m down spaced the samples 40x too far
      apart and traced nothing but the corners.
    * Otherwise the plan's reported altitude, unless it is a near-zero
      RelativeAltitude beside a real MSL figure: then the aircraft's height
      above the DEM beneath it - ``AOIService.rescued_agl``, the rule AOI
      geolocation applies. Like estimate_aoi_gps, that needs the geoid: an
      MSL figure is never differenced against the DEM without it.

    Either way, when the DEM beneath cannot say, the reported altitude.

    Returns:
        tuple: (agl_m, terrain_elevation_m or None, complete).
    """
    agl = plan.reported_agl_m
    terrain_elevation = None
    complete = True
    if anchored(plan):
        if _terrain_on(terrain_service):
            beneath = terrain_service.get_elevation(
                plan.camera.lat, plan.camera.lon, offline_only=offline_only)
            if _answered(beneath):
                height = plan.anchor_elevation_m + plan.reported_agl_m - beneath.elevation_m
                if height > 0:
                    agl = height
                    terrain_elevation = beneath.elevation_m
            else:
                complete = False
    elif (plan.altitude_is_ato and _aoi_service().low_ato_rescue_applies(agl, plan.absolute_alt_m)
            and plan.geoid_corrected_alt_m is not None and _terrain_on(terrain_service)):
        beneath = terrain_service.get_elevation(
            plan.camera.lat, plan.camera.lon, offline_only=offline_only)
        if _answered(beneath):
            terrain_agl = _aoi_service().rescued_agl(
                agl, plan.absolute_alt_m, plan.geoid_corrected_alt_m, beneath.elevation_m)
            if terrain_agl is not None:
                agl = terrain_agl
                terrain_elevation = beneath.elevation_m
        else:
            complete = False
    if agl <= 0:
        agl = plan.reported_agl_m if plan.reported_agl_m > 0 else 1.0
    return agl, terrain_elevation, complete


def camera_altitude(plan, agl_m, terrain_service, offline_only):
    """The aircraft's height for refinement, chosen as AOI geolocation chooses it.

    The flight anchor first (:func:`anchored`): anchor + the plan's ATO,
    datum-free, whatever ``agl_m`` the rays were cast from - adding the
    anchor to a height above the terrain counts the relief twice. Otherwise the MSL figure less the
    geoid, cross-checked against the relief beneath the aircraft; otherwise
    that relief alone (the DEM beneath the aircraft plus the altitude).

    Args:
        plan: The frame's FootprintPlan.
        agl_m: The start altitude (:func:`start_agl`).
        terrain_service: Where DEM reads go; must be enabled.
        offline_only: Read the DEM cache-only.

    Returns:
        tuple: (CameraAltitude, complete).
    """
    if anchored(plan):
        return CameraAltitude(plan.anchor_elevation_m + plan.reported_agl_m, True, agl_m), True
    beneath = terrain_service.get_elevation(
        plan.camera.lat, plan.camera.lon, offline_only=offline_only)
    complete = _answered(beneath)
    beneath_m = beneath.elevation_m if complete else None
    elevation = plan.geoid_corrected_alt_m
    if elevation is None and beneath_m is not None:
        elevation = beneath_m + agl_m
    return CameraAltitude(elevation, False, agl_m, beneath_m), complete


def refine_points(camera, pixels, points, altitude, terrain_service, offline_only):
    """Move each ray's ground point onto the DEM.

    Each point is re-cast from the aircraft's height above the DEM where the
    ray last landed (``altitude``, a :class:`CameraAltitude`), until it
    moves less than ``REFINE_TOLERANCE_M`` or ``REFINE_ITERATIONS`` passes
    are spent. A point whose DEM read misses keeps where it had got to.

    Returns:
        tuple: (points, resolution_m or None, complete).
    """
    refined = list(points)
    resolution = None
    complete = True
    for i, (lat, lon) in enumerate(points):
        u, v = pixels[i]
        cur_lat, cur_lon = lat, lon
        try:
            for _iteration in range(REFINE_ITERATIONS):
                beneath = terrain_service.get_elevation(cur_lat, cur_lon, offline_only=offline_only)
                if not _answered(beneath):
                    complete = False
                    break
                if beneath.resolution_m:
                    resolution = beneath.resolution_m
                moved = camera.ground_position(u, v, altitude.effective_agl(beneath.elevation_m))
                if moved is None:
                    break
                new_lat, new_lon = moved
                dlat_m = (new_lat - cur_lat) * _METRES_PER_DEGREE_LAT
                dlon_m = (new_lon - cur_lon) * _METRES_PER_DEGREE_LAT * math.cos(math.radians(cur_lat))
                cur_lat, cur_lon = new_lat, new_lon
                if math.hypot(dlat_m, dlon_m) < REFINE_TOLERANCE_M:
                    break
        except Exception as e:  # noqa: BLE001 - one bad read must not lose the footprint
            complete = False
            LoggerService().debug(f"Footprint refinement failed at ({lat:.6f}, {lon:.6f}): {e}")
        refined[i] = (cur_lat, cur_lon)
    return refined, resolution, complete


def project_frame(plan, terrain_service=None, offline_only=True):
    """Project a plan's frame edges onto the ground.

    Args:
        plan: The frame's FootprintPlan.
        terrain_service: Where DEM reads go; None projects over flat ground.
        offline_only: Read the DEM cache-only (the UI thread).

    Returns:
        FootprintProjection
    """
    return _project_quad(plan, plan.frame_px(), terrain_service, offline_only)


def project_view(plan, terrain_service=None, offline_only=True):
    """Project a plan's view - the map's zoom box - onto the ground.

    The frame's projection applied to the visible rectangle: the same start
    altitude, spacing and refinement, so the worker that has run the plan
    has downloaded every point the box reads.

    Returns:
        FootprintProjection, or None for a plan without a view.
    """
    if plan.view_px is None:
        return None
    return _project_quad(plan, list(plan.view_px), terrain_service, offline_only)


def _project_quad(plan, corners_px, terrain_service, offline_only):
    agl, terrain_elevation, complete = start_agl(plan, terrain_service, offline_only)
    camera = plan.camera
    pixels = edge_pixels(corners_px, camera.nadir_gsd_m(agl), plan.spacing_m)

    points = []
    for u, v in pixels:
        ground = camera.ground_position(u, v, agl)
        if ground is None:
            return FootprintProjection(pixels, None, agl, terrain_elevation,
                                       plan.spacing_m, complete)
        points.append(ground)

    resolution = plan.spacing_m
    if _terrain_on(terrain_service):
        altitude, altitude_complete = camera_altitude(plan, agl, terrain_service, offline_only)
        complete = complete and altitude_complete
        # Without an elevation the DEM beneath the aircraft missed, which
        # has already marked the projection incomplete: the worker fetches
        # it, and refines then.
        if altitude.elevation_m is not None:
            points, seen_resolution, refined_complete = refine_points(
                camera, pixels, points, altitude, terrain_service, offline_only)
            resolution = seen_resolution or resolution
            complete = complete and refined_complete
    return FootprintProjection(pixels, points, agl, terrain_elevation, resolution, complete)


def fetch_footprint_terrain(plan, terrain_service):
    """Download the DEM data a plan's footprint reads, if missing.

    The worker-thread half of :func:`project_frame` and
    :func:`project_view`: the same projections, with each read that misses
    the cache going to the network.

    Args:
        plan: The FootprintPlan the map could not complete.
        terrain_service: The calling thread's own TerrainService, built there
            with the geoid off.

    Returns:
        bool: True when something was downloaded, i.e. the map's footprint
        would now be drawn differently.
    """
    # Lazy: the terrain package brings pyproj, which the map's import of
    # this module does not otherwise need.
    from core.services.terrain.CacheFirstTerrain import CacheFirstTerrain
    reader = CacheFirstTerrain(terrain_service)
    project_frame(plan, reader, offline_only=False)
    project_view(plan, reader, offline_only=False)
    return reader.downloaded
