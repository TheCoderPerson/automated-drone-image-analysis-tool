"""
FrameGeometry - a public camera pose + intrinsics snapshot for one image frame.

Promoted out of ``ImageService._get_projection_context`` so the Coverage/POD
pipeline (and, eventually, CoverageExtentService) can collect a frame's geometry
once, in one place. It carries pose (lat/lon/AGL/yaw/pitch/roll) and intrinsics
(focal, sensor, image size, principal point) but deliberately performs **no**
terrain access: ``cam_elev_m`` is left for the caller to resolve against the
frame's own DEM so the datum rule ``cam_elev = DEM(nadir) + AGL`` holds by
construction (a constant vertical datum offset cancels).

Lives in the image package (pose/intrinsics is image metadata), keeping the
dependency flow one-way: coverage -> image, never the reverse.
"""

from dataclasses import dataclass
from typing import Optional, Tuple, TYPE_CHECKING

from helpers.LocationInfo import LocationInfo

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids importing ImageService
    from core.services.image.ImageService import ImageService

# BearingResult.confidence is never set != 1.0 by BearingCalculationService and is
# not persisted in ADIAT_Data.xml (only bearing / bearing_source / bearing_quality
# are). So the persisted quality string is the actual confidence signal available
# for track-interpolated ("calculated") yaw.
#
# 'measured' marks a yaw that was not interpolated at all but supplied per frame
# by the aircraft's own orientation solution (a Wingtra geotags CSV). It reaches
# ImageService through the same calculated-bearing slot, so it needs its own
# rung here or it would be scored like a guess.
BEARING_QUALITY_MEASURED = 'measured'
BEARING_QUALITY_CONFIDENCE = {
    BEARING_QUALITY_MEASURED: 1.0,
    'good': 0.9,
    'turn_inferred': 0.6,
    'gap': 0.4,
    'hover_estimate': 0.3,
}
# Image-dict keys an externally supplied per-frame pose is written to (a
# Wingtra geotags CSV), beside the long-standing 'bearing'. ImageService reads
# all three back through ``ImageService.pose_kwargs`` - one definition, so a
# consumer that builds an ImageService from an image dict cannot keep the
# heading and drop the tilt.
GEOTAG_PITCH_KEY = 'geotag_pitch'
GEOTAG_ROLL_KEY = 'geotag_roll'

DEFAULT_CALCULATED_CONFIDENCE = 0.5   # 'calculated' yaw with unknown/absent quality
NO_YAW_CONFIDENCE = 0.25              # no yaw metadata at all -> assumed 0 deg


@dataclass
class FrameGeometry:
    """Camera pose + intrinsics for a single frame (see module docstring)."""

    lat: float                                   # camera nadir point (EXIF GPS)
    lon: float
    agl_m: float                                 # custom override, else per-image AGL, else reported
    yaw_deg: float                               # camera yaw, 0=N, 90=E
    pitch_deg: float                             # 0 = horizon, -90 = nadir
    roll_deg: float                              # gimbal roll; 0 when |roll|>90 (inverted-gimbal flag)
    focal_mm: float
    sensor_mm: Tuple[float, float]               # (width_mm, height_mm)
    image_size: Tuple[int, int]                  # (width_px, height_px)
    principal_point_mm: Optional[Tuple[float, float]]  # None -> image center
    yaw_source: str                              # 'gimbal' | 'flight' | 'calculated' | 'default'
    bearing_confidence: float                    # 1.0 for gimbal/flight; mapped for 'calculated'; 0.25 for 'default'
    asl_alt_m: Optional[float] = None            # raw EXIF GPSAltitude (datum fallback only)
    cam_elev_m: Optional[float] = None           # filled by the caller: DEM(nadir) + agl_m
    # Azimuth of the axis roll_deg rotates about; None = camera-yaw axis.
    # WALDO processor version >= 6 expresses roll about the FLIGHT axis -
    # rolling about the wrong axis mirrors the footprint across the track.
    roll_axis_deg: Optional[float] = None
    # True when agl_m came from the image and is already height above the
    # TERRAIN (WALDO pre-pass), not above the takeoff point. Such a frame
    # must neither inform nor receive the takeoff-altitude anchor.
    agl_terrain_referenced: bool = False

    @classmethod
    def from_image_service(cls, image_service: "ImageService",
                           custom_altitude_ft: Optional[float] = None,
                           bearing_quality: Optional[str] = None,
                           agl_override_ft: Optional[float] = None
                           ) -> Optional["FrameGeometry"]:
        """Collect pose + intrinsics from an ``ImageService``.

        Returns ``None`` when GPS, intrinsics, image size, or a positive AGL is
        unavailable. Performs no terrain access (``cam_elev_m`` stays ``None``).

        Args:
            image_service: the source ImageService.
            custom_altitude_ft: the operator's custom altitude in feet; when > 0
                it wins over everything, as it does on every other surface
                (``WingtraDataService.resolve_altitude_ft``).
            bearing_quality: persisted ``bearing_quality`` string for the frame,
                used to set confidence when yaw falls back to track interpolation.
            agl_override_ft: a per-image AGL in feet (e.g. a Wingtra geotag);
                used when there is no custom altitude, ahead of the XMP AGL.
        """
        try:
            gps = LocationInfo.get_gps(exif_data=image_service.exif_data)
            if not gps:
                return None
            lat = gps['latitude']
            lon = gps['longitude']

            intrinsics = image_service.get_camera_intrinsics()
            if intrinsics is None:
                return None

            image_size = cls._resolve_image_size(image_service)
            if image_size is None:
                return None

            agl_m = cls._resolve_agl_m(image_service, custom_altitude_ft, agl_override_ft)
            if agl_m is None or agl_m <= 0:
                return None

            yaw_deg, yaw_source = image_service.get_camera_yaw_with_source()
            if yaw_deg is None:
                yaw_deg = 0.0
                yaw_source = 'default'

            pitch_deg = image_service.get_camera_pitch()
            if pitch_deg is None:
                pitch_deg = -90.0

            roll_deg = image_service.get_gimbal_roll() or 0.0
            if abs(roll_deg) > 90.0:
                roll_deg = 0.0

            roll_axis_deg = None
            if roll_deg:
                try:
                    axis_raw = image_service.get_roll_axis_azimuth()
                    roll_axis_deg = float(axis_raw) if axis_raw is not None else None
                except Exception:
                    roll_axis_deg = None

            return cls(
                lat=lat,
                lon=lon,
                agl_m=agl_m,
                yaw_deg=yaw_deg,
                pitch_deg=pitch_deg,
                roll_deg=roll_deg,
                focal_mm=intrinsics['focal_length_mm'],
                sensor_mm=(intrinsics['sensor_width_mm'], intrinsics['sensor_height_mm']),
                image_size=image_size,
                principal_point_mm=None,
                yaw_source=yaw_source,
                bearing_confidence=cls._confidence_for(yaw_source, bearing_quality),
                asl_alt_m=cls._gps_altitude_m(image_service),
                cam_elev_m=None,
                roll_axis_deg=roll_axis_deg,
                agl_terrain_referenced=cls._agl_terrain_referenced(
                    image_service, custom_altitude_ft, agl_override_ft),
            )
        except Exception:
            return None

    @staticmethod
    def _resolve_image_size(image_service) -> Optional[Tuple[int, int]]:
        """(width_px, height_px) from the loaded array, else the file header or EXIF.

        Never reads ``img_array`` on a service whose pixels are not loaded:
        the property decodes on first access, which cost the altitude anchor a
        full-frame decode per sampled image just to learn a size.
        """
        if getattr(image_service, 'pixels_loaded', True):
            arr = getattr(image_service, 'img_array', None)
            if arr is not None:
                h, w = arr.shape[:2]
                return int(w), int(h)
        else:
            try:
                w, h = image_service.get_image_size()
                return int(w), int(h)
            except Exception:
                pass
        try:
            import piexif
            exif = image_service.exif_data.get("Exif", {})
            w = exif.get(piexif.ExifIFD.PixelXDimension)
            h = exif.get(piexif.ExifIFD.PixelYDimension)
            if w and h:
                return int(w), int(h)
        except Exception:
            pass
        return None

    @staticmethod
    def _gps_altitude_m(image_service) -> Optional[float]:
        """Raw EXIF GPS altitude: the input the geoid-subtracting chains expect.

        ``get_asl_altitude`` is already orthometric for WALDO imagery, so
        reading it here subtracted the geoid twice downstream.
        """
        getter = getattr(image_service, 'get_gps_altitude', None)
        if getter is None:  # duck-typed services predating the split
            getter = image_service.get_asl_altitude
        return getter('m')

    @staticmethod
    def _agl_terrain_referenced(image_service, custom_altitude_ft, agl_override_ft) -> bool:
        """Whether the image's own AGL (no override in force) is terrain-referenced."""
        if agl_override_ft is not None and agl_override_ft > 0:
            return False
        if custom_altitude_ft is not None and custom_altitude_ft > 0:
            return False
        predicate = getattr(image_service, 'agl_is_terrain_referenced', None)
        try:
            return predicate() is True if predicate is not None else False
        except Exception:
            return False

    @staticmethod
    def _resolve_agl_m(image_service, custom_altitude_ft, agl_override_ft) -> Optional[float]:
        """AGL in meters by priority: operator custom -> per-image AGL -> XMP AGL."""
        if custom_altitude_ft is not None and custom_altitude_ft > 0:
            return custom_altitude_ft / 3.28084
        if agl_override_ft is not None and agl_override_ft > 0:
            return agl_override_ft / 3.28084
        return image_service.get_relative_altitude('m')

    @staticmethod
    def _confidence_for(yaw_source: str, bearing_quality: Optional[str]) -> float:
        if yaw_source in ('gimbal', 'flight'):
            return 1.0
        if yaw_source == 'calculated':
            return BEARING_QUALITY_CONFIDENCE.get(bearing_quality, DEFAULT_CALCULATED_CONFIDENCE)
        return NO_YAW_CONFIDENCE
