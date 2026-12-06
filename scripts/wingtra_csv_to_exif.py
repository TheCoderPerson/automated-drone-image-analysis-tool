"""
wingtra_csv_to_exif.py - embed Wingtra geotags into the images themselves.

Reads a WingtraHub geotags CSV (the Pix4D omega/phi/kappa export) and writes
each matching JPEG's pose into its own metadata, so the images carry their
heading, tilt and position without the CSV beside them.

The CSV is read, matched and converted by ADIAT's own
``core.services.image.WingtraDataService`` and the tags are written with
ADIAT's own XMP writer, so this script and the viewer cannot disagree about a
pose or an altitude, and nothing external (exiftool) is needed. Run it from
the ADIAT source tree with ADIAT's Python environment.

Usage:
    python scripts/wingtra_csv_to_exif.py CSV IMAGE_DIR --output-dir OUT [options]
    python scripts/wingtra_csv_to_exif.py CSV IMAGE_DIR --in-place [options]

One of --output-dir or --in-place is required: modifying the originals is a
decision, never a default.

Options:
    --output-dir DIR   Write modified copies to DIR; the originals are untouched.
    --in-place         Modify the original files. There is no undo.
    --terrain-agl      Also write each image's AGL: the CSV altitude less the
                       geoid undulation less the terrain beneath the photo.
    --agl METERS       Also write one AGL for every image (the height above the
                       ground being flown over).

What is written (XMP, drone-dji namespace - ADIAT reads it for any camera make):
    GimbalYawDegree, GimbalPitchDegree, GimbalRollDegree
        The camera's full pose from omega, phi and kappa, not kappa alone.
    RelativeAltitude, with AltitudeType = "terrain"
        Only with --terrain-agl or --agl. The marker tells ADIAT the value is
        height above the terrain, not above the takeoff point (which is what
        RelativeAltitude means in a DJI image).
    AbsoluteAltitude, and EXIF GPSAltitude
        The orthometric (sea-level) height, and only when the geoid model is
        available: the CSV altitude is a WGS84 ellipsoidal height, and written
        as "sea level" unconverted it is wrong by the local geoid undulation -
        tens of metres. Without the geoid the camera's own values stay.
    EXIF GPSLatitude, GPSLongitude
        The CSV's (post-processed) position.

Deliberately not written: EXIF Make - the camera's own make keeps ADIAT's
sensor lookup, and so GSD, working - and drone-dji Flight*Degree, the
aircraft body's attitude, which the CSV does not record.

Only JPEG files are written; other formats are reported and skipped.
"""

import argparse
import math
import os
import shutil
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import piexif  # noqa: E402 - after the app path is set up

from core.services.image.WingtraDataService import (  # noqa: E402
    MAX_REPORTED_ERRORS,
    GeotagSource,
    WingtraImageData,
    assign_geotags,
    compute_agl,
    image_key,
    opk_to_camera_pose,
    parse_wingtra_csv,
    summarize_agl,
)
from helpers.MetaDataHelper import DRONE_DJI_NS, XMP_ALTITUDE_TYPE_TERRAIN, MetaDataHelper  # noqa: E402

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.tif', '.tiff', '.png', '.dng', '.arw')
WRITABLE_EXTENSIONS = ('.jpg', '.jpeg')


@dataclass
class ImagePlan:
    """What will be written into one image."""
    source_path: str
    data: WingtraImageData
    yaw: float
    pitch: float
    roll: float
    agl_m: Optional[float] = None
    orthometric_m: Optional[float] = None


# ---------------------------------------------------------------------------
# arguments
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Embed Wingtra geotags (pose, position, optionally AGL) into JPEG metadata.')
    parser.add_argument('csv_file', help='WingtraHub geotags CSV')
    parser.add_argument('image_directory', help='Folder holding the images the CSV names')
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--output-dir', help='Write modified copies here; the originals are untouched')
    target.add_argument('--in-place', action='store_true', help='Modify the original files (no undo)')
    altitude = parser.add_mutually_exclusive_group()
    altitude.add_argument('--terrain-agl', action='store_true',
                          help='Write each image\'s AGL from the terrain beneath it')
    altitude.add_argument('--agl', type=float, metavar='METERS',
                          help='Write one AGL (metres above the ground flown over) for every image')
    return parser


# ---------------------------------------------------------------------------
# planning: matching, pose, altitude
# ---------------------------------------------------------------------------

def list_images(image_directory: str) -> List[dict]:
    """Image dicts for every image file directly in *image_directory*."""
    images = []
    for name in sorted(os.listdir(image_directory)):
        path = os.path.join(image_directory, name)
        if os.path.isfile(path) and name.lower().endswith(IMAGE_EXTENSIONS):
            images.append({'path': path, 'name': name})
    return images


def build_terrain_service():
    """A terrain service for the AGL and geoid lookups, or None."""
    try:
        from core.services.terrain.TerrainService import TerrainService
        try:
            from core.services.SettingsService import SettingsService
            return TerrainService(settings_service=SettingsService())
        except Exception:  # noqa: BLE001 - settings are optional here
            return TerrainService()
    except Exception as e:  # noqa: BLE001 - reported, the pose is still written
        print(f"Warning: terrain service unavailable ({e}); no AGL or sea-level altitude will be written.")
        return None


def orthometric_height(data: WingtraImageData, terrain_service) -> Optional[float]:
    """The CSV's ellipsoidal height converted to sea level, or None without
    a geoid undulation for the position."""
    if terrain_service is None:
        return None
    try:
        undulation = terrain_service.get_geoid_undulation(data.latitude, data.longitude)
    except Exception:  # noqa: BLE001 - no geoid, no conversion
        return None
    if undulation is None or not math.isfinite(undulation):
        return None
    return data.altitude_asl - undulation


def plan_images(parsed: Dict[str, WingtraImageData], csv_path: str, images: Sequence[dict],
                terrain_service=None, terrain_agl: bool = False,
                constant_agl: Optional[float] = None) -> Tuple[List[ImagePlan], List[str], List[str]]:
    """Match the CSV to the images and work out every value to write.

    Returns:
        (plans, CSV names with no image, notes for the operator)
    """
    notes: List[str] = []
    assignment = assign_geotags([GeotagSource(path=csv_path, rows=parsed)], images)
    by_key = {image_key(image): image for image in images}
    matched = [(by_key[key]['path'], data) for key, (_, data) in assignment.matches.items()]
    unmatched = list(assignment.unmatched_csv.get(csv_path, []))
    if assignment.ambiguous:
        notes.append(f"{len(assignment.ambiguous)} CSV row(s) name more than one image and were skipped")

    if terrain_agl:
        rows = [data for _, data in matched]
        compute_agl(rows, terrain_service=terrain_service)
        summary = summarize_agl(rows)
        notes.append(f"AGL computed for {summary.computed} of {len(rows)} image(s)")
        for issue, count in sorted(summary.issues.items()):
            notes.append(f"  no AGL for {count} image(s): {issue.replace('_', ' ')}")

    plans = []
    for path, data in sorted(matched):
        yaw, pitch, roll = opk_to_camera_pose(data.omega, data.phi, data.kappa)
        agl = constant_agl if constant_agl is not None else (data.altitude_agl if terrain_agl else None)
        plans.append(ImagePlan(path, data, yaw, pitch, roll, agl_m=agl,
                               orthometric_m=orthometric_height(data, terrain_service)))
    if plans and all(plan.orthometric_m is None for plan in plans):
        notes.append("Geoid unavailable: GPSAltitude and AbsoluteAltitude left as the camera recorded them")
    return plans, unmatched, notes


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------

def xmp_fields(plan: ImagePlan) -> List[Tuple[str, str, str]]:
    """The drone-dji XMP fields for one image."""
    fields = [
        (DRONE_DJI_NS, "GimbalYawDegree", f"{plan.yaw:+.4f}"),
        (DRONE_DJI_NS, "GimbalPitchDegree", f"{plan.pitch:+.4f}"),
        (DRONE_DJI_NS, "GimbalRollDegree", f"{plan.roll:+.4f}"),
    ]
    if plan.agl_m is not None:
        fields.append((DRONE_DJI_NS, "RelativeAltitude", f"{plan.agl_m:+.4f}"))
        fields.append((DRONE_DJI_NS, "AltitudeType", XMP_ALTITUDE_TYPE_TERRAIN))
    if plan.orthometric_m is not None:
        fields.append((DRONE_DJI_NS, "AbsoluteAltitude", f"{plan.orthometric_m:+.4f}"))
    return fields


def _dms(value: float):
    """Degrees as the EXIF degrees/minutes/seconds rationals."""
    value = abs(value)
    degrees = int(value)
    minutes_float = (value - degrees) * 60
    minutes = int(minutes_float)
    seconds = round((minutes_float - minutes) * 60 * 10000)
    if seconds >= 600000:
        seconds -= 600000
        minutes += 1
    if minutes >= 60:
        minutes -= 60
        degrees += 1
    return ((degrees, 1), (minutes, 1), (seconds, 10000))


def gps_ifd_updates(plan: ImagePlan) -> dict:
    """EXIF GPS tags for one image: position always, altitude only at sea level."""
    data = plan.data
    updates = {
        piexif.GPSIFD.GPSLatitudeRef: b'N' if data.latitude >= 0 else b'S',
        piexif.GPSIFD.GPSLatitude: _dms(data.latitude),
        piexif.GPSIFD.GPSLongitudeRef: b'E' if data.longitude >= 0 else b'W',
        piexif.GPSIFD.GPSLongitude: _dms(data.longitude),
    }
    if plan.orthometric_m is not None:
        updates[piexif.GPSIFD.GPSAltitudeRef] = 0 if plan.orthometric_m >= 0 else 1
        updates[piexif.GPSIFD.GPSAltitude] = (round(abs(plan.orthometric_m) * 1000), 1000)
    return updates


def write_image(plan: ImagePlan, target_path: str) -> Optional[str]:
    """Write one image's tags into *target_path*.

    Returns:
        A warning when the GPS block could not be rewritten (the pose still
        was), else None. Raises when the pose could not be written.
    """
    MetaDataHelper.add_xmp_fields(target_path, xmp_fields(plan))
    try:
        exif = piexif.load(target_path)
        exif.setdefault('GPS', {}).update(gps_ifd_updates(plan))
        piexif.insert(piexif.dump(exif), target_path)
    except Exception as e:  # noqa: BLE001 - the pose is the essential part
        return f"GPS position not updated ({e})"
    return None


def target_for(plan: ImagePlan, output_dir: Optional[str]) -> str:
    if not output_dir:
        return plan.source_path
    target = os.path.join(output_dir, os.path.basename(plan.source_path))
    shutil.copy2(plan.source_path, target)
    return target


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def run(argv=None) -> int:
    args = build_parser().parse_args(argv)

    if not os.path.isfile(args.csv_file):
        print(f"Error: CSV file not found: {args.csv_file}")
        return 1
    if not os.path.isdir(args.image_directory):
        print(f"Error: image directory not found: {args.image_directory}")
        return 1
    output_dir = os.path.abspath(args.output_dir) if args.output_dir else None
    if output_dir and os.path.normcase(output_dir) == os.path.normcase(os.path.abspath(args.image_directory)):
        print("Error: --output-dir is the image directory; use --in-place to modify the originals")
        return 1
    if args.agl is not None and not args.agl > 0:
        print("Error: --agl must be a positive number of metres")
        return 1

    print(f"Reading {args.csv_file}")
    parsed, errors = parse_wingtra_csv(args.csv_file)
    for error in errors[:MAX_REPORTED_ERRORS]:
        print(f"  skipped: {error}")
    if len(errors) > MAX_REPORTED_ERRORS:
        print(f"  ... and {len(errors) - MAX_REPORTED_ERRORS} more")
    if not parsed:
        print("Error: no usable rows in the CSV")
        return 1
    print(f"  {len(parsed)} usable row(s)")

    images = list_images(args.image_directory)
    terrain = build_terrain_service()
    plans, unmatched, notes = plan_images(
        parsed, os.path.abspath(args.csv_file), images, terrain_service=terrain,
        terrain_agl=args.terrain_agl, constant_agl=args.agl)
    for note in notes:
        print(note)
    if not plans:
        print("Error: no image in the folder matches a CSV row")
        return 1

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        print(f"Writing copies to {output_dir}")
    else:
        print("Modifying the original files")

    written = skipped = failed = 0
    for plan in plans:
        name = os.path.basename(plan.source_path)
        if not name.lower().endswith(WRITABLE_EXTENSIONS):
            print(f"  {name}: skipped - only JPEG files are written")
            skipped += 1
            continue
        try:
            warning = write_image(plan, target_for(plan, output_dir))
        except Exception as e:  # noqa: BLE001 - one image's failure is reported, the rest go on
            print(f"  {name}: FAILED - {e}")
            failed += 1
            continue
        agl = f" AGL={plan.agl_m:.1f} m" if plan.agl_m is not None else ""
        print(f"  {name}: yaw={plan.yaw:.1f} pitch={plan.pitch:.1f} roll={plan.roll:.1f}{agl}")
        if warning:
            print(f"    warning: {warning}")
        written += 1

    print("\nSummary:")
    print(f"  Written: {written}")
    if skipped:
        print(f"  Skipped (not JPEG): {skipped}")
    if failed:
        print(f"  Failed: {failed}")
    print(f"  CSV rows with no image in the folder: {len(unmatched)}")
    return 2 if failed else 0


def main():
    sys.exit(run())


if __name__ == '__main__':
    main()
