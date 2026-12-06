"""Reading a Wingtra photogrammetry CSV, and turning it into per-image data.

A Wingtra flight exports one CSV row per photo ("Pix4D" geotags format):
position, absolute altitude, and the omega/phi/kappa orientation triple.
ADIAT reads it to supply the heading, tilt and altitude that Wingtra imagery
does not carry in its own metadata.

Parsing that file, matching its rows against the loaded results and turning
its absolute altitudes into heights above the ground is business logic and
I/O; it lives here rather than in ``WingtraDataController`` (CLAUDE.md 2.1).
What stays in the controller is the file prompt, the summary dialog, and
writing the results into the viewer's image dicts.

**The altitude is the part to be careful with.** The CSV's ``altitude`` is a
GNSS height above the WGS84 **ellipsoid**; the terrain service answers in
orthometric metres. ``AGL = h - N - DEM`` where ``N`` is the geoid
undulation. Skipping ``N`` is wrong by the undulation itself, in whichever
direction the local geoid lies: it *understates* AGL by 20-30 m across CONUS
(N < 0) and *overstates* it by 40-55 m across much of Europe (N > 0) - the
one direction an AGL must never err in. So when the geoid is unavailable no
AGL is produced at all; the image falls back to the operator's custom
altitude. The result is a genuine terrain-referenced **AGL**, never an ATO
(CLAUDE.md 2.11).

**Orientation.** omega/phi/kappa follow the Pix4D convention: the
camera-to-world rotation ``R = Rx(omega) Ry(phi) Rz(kappa)`` with the camera
frame X right, Y up (image top), Z backward, and the world frame East-North-Up.
:func:`opk_to_camera_pose` converts that into ADIAT's yaw/pitch/roll camera
model (``PhotogrammetryHelper.build_camera_to_ned``) exactly, so a tilted
frame's footprint and AOI positions are cast from the pose it was actually
taken at rather than assumed to be nadir.
"""

import csv
import math
import os
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image

from core.services.LoggerService import LoggerService
from core.services.SettingsService import SettingsService
from core.services.image.FrameGeometry import (
    BEARING_QUALITY_MEASURED, GEOTAG_PITCH_KEY, GEOTAG_ROLL_KEY
)
from core.services.terrain import GeoidGrid
from core.services.terrain.TerrainService import TerrainService

METERS_TO_FEET = 3.28084

# The per-image AGL a geotags CSV supplies (GEOTAG_PITCH_KEY and
# GEOTAG_ROLL_KEY, beside 'bearing', carry its pose; see FrameGeometry).
WINGTRA_AGL_KEY = 'wingtra_agl_ft'

# The values a geotag replaces, saved the first time one is applied so
# removing the geotags puts back exactly what the results file had.
_SAVED_KEY = '_wingtra_saved'
_RESTORED_KEYS = ('bearing', 'bearing_quality')

# EXIF Make written by Wingtra's own payloads (RGB61). The older WingtraOne
# payload is a stock Sony RX1R II and says SONY, so the make alone cannot
# rule an image out - a geotags CSV naming it is the stronger evidence.
WINGTRA_MAKE = 'WINGTRA'

# EXIF tag 271 (Make). Read through PIL rather than piexif: piexif drops the
# last byte of every ASCII tag, which corrupts the unterminated strings
# Wingtra payloads write.
_EXIF_MAKE_TAG = 271

# How a results file was linked to its geotags CSVs, persisted in
# ADIAT_Data.xml so reopening the results neither re-asks nor forgets.
GEOTAGS_LOADED = 'loaded'
GEOTAGS_DECLINED = 'declined'

REQUIRED_COLUMNS = [
    'image', 'latitude', 'longitude', 'altitude',
    'omega', 'phi', 'kappa'
]

# Header spellings accepted for each field (case-insensitive, exact after
# trimming). Deliberately no yaw/pitch/roll/heading aliases: those name a
# different convention (Agisoft's yaw is clockwise, kappa is
# counter-clockwise), and reading one as the other mirrors every heading.
COLUMN_ALIASES = {
    'image': ['# image name', 'image name', 'image', 'image_name', 'filename', 'name', 'file'],
    'latitude': ['latitude [decimal degrees]', 'latitude', 'lat'],
    'longitude': ['longitude [decimal degrees]', 'longitude', 'lon', 'long'],
    'altitude': ['altitude [meter]', 'altitude [meters]', 'altitude', 'alt'],
    'omega': ['omega [degrees]', 'omega [degree]', 'omega'],
    'phi': ['phi [degrees]', 'phi [degree]', 'phi'],
    'kappa': ['kappa [degrees]', 'kappa [degree]', 'kappa'],
    'accuracy_h': ['accuracy horizontal [meter]', 'accuracy horizontal [meters]',
                   'accuracy_h', 'accuracy_horizontal', 'h_accuracy', 'horizontal_accuracy'],
    'accuracy_v': ['accuracy vertical [meter]', 'accuracy vertical [meters]',
                   'accuracy_v', 'accuracy_vertical', 'v_accuracy', 'vertical_accuracy']
}

_COLUMN_LABELS = {
    'latitude': 'latitude', 'longitude': 'longitude', 'altitude': 'altitude',
    'omega': 'omega', 'phi': 'phi', 'kappa': 'kappa',
}

# Errors beyond this many are summarised rather than listed; a malformed
# export produces one per row and the operator only needs the shape of it.
MAX_REPORTED_ERRORS = 10

# An AGL outside this band is a wrong number, not a flight: a datum mix-up,
# a CSV exported in another vertical reference, or the DEM answering for the
# wrong place. A mapping flight never captures from within a few metres of
# the ground, and none flies two kilometres above it. Rejected values are
# reported rather than clamped - clamping hid exactly these errors.
MIN_PLAUSIBLE_AGL_M = 5.0
MAX_PLAUSIBLE_AGL_M = 2000.0

# Why an image has no AGL (``WingtraImageData.agl_issue``).
AGL_NO_TERRAIN = 'no_terrain'          # no DEM answer at this position
AGL_NO_GEOID = 'no_geoid'              # DEM answered, geoid model unavailable
AGL_IMPLAUSIBLE = 'implausible'        # computed, but outside the plausible band
AGL_TERRAIN_DISABLED = 'terrain_disabled'  # terrain elevation turned off in Preferences
AGL_CANCELLED = 'cancelled'            # the operator stopped the lookups

# How many source images are inspected to decide whether imagery needs
# geotags at all. A flight's frames share a camera, so a few are enough.
GEOTAG_GATE_SAMPLE = 3

# Rank of an image relative to the CSV naming it (lower is closer).
_RANK_SAME_FOLDER = 0
_RANK_CHILD_FOLDER = 1     # the CSV sits one folder up (photos moved into a subfolder)
_RANK_DESCENDANT = 2       # further below the CSV's folder
_RANK_ELSEWHERE = 3


@dataclass
class WingtraImageData:
    """Wingtra orientation and position data for a single image."""
    image_name: str
    latitude: float
    longitude: float
    altitude_asl: float  # metres; WGS84 ellipsoidal height, as WingtraHub exports it
    omega: float         # degrees, rotation about East (Pix4D convention)
    phi: float           # degrees, rotation about North
    kappa: float         # degrees, rotation about Up (counter-clockwise)
    accuracy_h: float
    accuracy_v: float
    altitude_agl: Optional[float] = field(default=None)  # metres (computed)
    agl_issue: Optional[str] = field(default=None)       # why altitude_agl is None
    rejected_agl: Optional[float] = field(default=None)  # the implausible value, for the report
    row: int = field(default=0)                          # CSV line number, for messages


@dataclass
class WingtraCsvCandidate:
    """A CSV near the source imagery that is shaped like Wingtra geotags and
    names at least one of the loaded results."""
    path: str
    row_count: int       # image rows in the CSV
    matched_count: int   # result images the CSV would be applied to
    covered: frozenset = field(default_factory=frozenset)  # their path keys


@dataclass
class GeotagSource:
    """One parsed geotags CSV."""
    path: str
    rows: Dict[str, WingtraImageData]


@dataclass
class GeotagAssignment:
    """Which CSV row each loaded image takes its geotag from.

    ``matches`` is keyed by :func:`image_key`. ``ambiguous`` lists rows that
    named several images equally well (two flights' ``DSC00001.JPG`` under
    one CSV); they are applied to none rather than guessed. ``superseded``
    counts images a later CSV also named, which kept the closer one.
    """
    matches: Dict[str, Tuple[str, WingtraImageData]] = field(default_factory=dict)
    ambiguous: List[str] = field(default_factory=list)
    unmatched_csv: Dict[str, List[str]] = field(default_factory=dict)
    unmatched_images: List[str] = field(default_factory=list)
    per_source: Dict[str, int] = field(default_factory=dict)
    superseded: int = 0

    def rows(self) -> List[WingtraImageData]:
        """The matched rows, each once."""
        seen = set()
        result = []
        for _, data in self.matches.values():
            if id(data) not in seen:
                seen.add(id(data))
                result.append(data)
        return result


@dataclass
class AglSummary:
    """The outcome of :func:`compute_agl` over a set of rows."""
    computed: int = 0
    min_m: Optional[float] = None
    max_m: Optional[float] = None
    issues: Dict[str, int] = field(default_factory=dict)

    @property
    def missing(self) -> int:
        return sum(self.issues.values())


@dataclass
class GeotagLoadReport:
    """What a geotags load matched, for the operator."""
    files: List[str]
    result_count: int
    matched_results: int
    matched_source_only: int
    unmatched_results: int
    unmatched_csv: int
    ambiguous: int
    errors: List[str]
    replaced_files: List[str]
    agl: AglSummary

    @property
    def has_problems(self) -> bool:
        """Anything the operator should hear about beyond the counts."""
        return bool(self.errors or self.ambiguous or self.agl.missing)


# ---------------------------------------------------------------------------
# altitude resolution
# ---------------------------------------------------------------------------

def wingtra_agl_ft(image: Optional[dict]) -> Optional[float]:
    """The per-image AGL a loaded geotags CSV wrote into *image*, in feet, or
    None when there is none (not Wingtra, no CSV, or no DEM answer)."""
    if not image:
        return None
    agl_ft = image.get(WINGTRA_AGL_KEY)
    if agl_ft is not None and agl_ft > 0:
        return agl_ft
    return None


def resolve_altitude_ft(image: Optional[dict], override_ft: Optional[float]) -> Optional[float]:
    """The altitude, in feet above the ground, to size *image* with.

    The operator override wins, as it does everywhere; otherwise the image's
    Wingtra per-image AGL. Wingtra imagery carries no RelativeAltitude, so
    without this fallback it has no GSD, no footprint and no AOI position.
    Every surface resolves through this one rule, so they all agree on where
    an AOI is and how big it is.

    Returns:
        Feet, or None to let the image's own metadata decide.
    """
    if override_ft is not None and override_ft > 0:
        return override_ft
    return wingtra_agl_ft(image)


def get_terrain_service(logger=None) -> Optional[TerrainService]:
    """The viewer's shared terrain service, or None when there is none.

    The instance :func:`core.services.image.AOIService._get_terrain_service`
    keeps, so Wingtra AGL is computed from the same elevation source as AOI
    positions, the GPS map and the person-size reference, and follows
    Preferences as they do: a change of DEM provider or local 3DEP tiles
    rebuilds it, and Offline Only is applied on every fetch. A private
    instance built on first use kept answering from whatever source was
    configured then, so after a provider change Wingtra AGL disagreed with
    every other altitude in the viewer.

    Called once per geotags load, not per image, so a failure costs one
    warning per load. The instance belongs to the UI thread; a worker thread
    builds its own (see :func:`attach_geotags`).
    """
    # Imported on use: AOIService brings ImageService (OpenCV, pandas) with
    # it, and nothing else in this module needs them.
    from core.services.image.AOIService import _get_terrain_service
    try:
        service = _get_terrain_service()
    except Exception as e:  # noqa: BLE001 - terrain is optional
        (logger or LoggerService()).warning(
            f"Could not initialize terrain service: {e}")
        return None
    if service is None:
        (logger or LoggerService()).warning(
            "Terrain service unavailable: Wingtra AGL not computed")
    return service


# ---------------------------------------------------------------------------
# orientation
# ---------------------------------------------------------------------------

def kappa_to_bearing(kappa: float) -> float:
    """Convert Wingtra's kappa to a geographic bearing, for a level camera.

    Kappa is counter-clockwise in the photogrammetric convention; a bearing
    is clockwise from north. Getting it the wrong way round mirrors every
    heading through north, and the two conventions agree at 0 and 180. This
    is :func:`opk_to_camera_pose`'s yaw when omega and phi are zero.
    """
    return (-float(kappa)) % 360


def _rot_x(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _rot_y(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def _rot_z(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


# ENU -> NED, and ADIAT's camera frame (X right, Y down, Z optical axis) ->
# Pix4D's (X right, Y up, Z backward).
_ENU_TO_NED = np.array([[0.0, 1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, -1.0]])
_ADIAT_TO_PIX4D_CAMERA = np.diag([1.0, -1.0, -1.0])


def opk_camera_to_ned(omega: float, phi: float, kappa: float) -> np.ndarray:
    """The camera-to-NED rotation (ADIAT camera axes) for a Pix4D OPK triple."""
    r_opk = (_rot_x(math.radians(omega)) @ _rot_y(math.radians(phi))
             @ _rot_z(math.radians(kappa)))
    return _ENU_TO_NED @ r_opk @ _ADIAT_TO_PIX4D_CAMERA


def opk_to_camera_pose(omega: float, phi: float, kappa: float) -> Tuple[float, float, float]:
    """Convert a Pix4D omega/phi/kappa triple to ADIAT's camera pose.

    ADIAT's camera model (``PhotogrammetryHelper.build_camera_to_ned``) is a
    yaw (azimuth of the image top for a nadir frame, of the optical axis
    otherwise), a pitch (-90 = nadir) and a roll about the horizontal heading
    axis (positive moves the optical axis to the left). Any orientation has
    exactly one such decomposition with ``|roll| < 90``, and this returns it,
    so ``build_camera_to_ned(pitch, yaw, roll)`` reproduces the CSV's
    rotation exactly.

    Returns:
        tuple: ``(yaw_deg in [0, 360), pitch_deg, roll_deg)``.
    """
    rotation = opk_camera_to_ned(omega, phi, kappa)
    x_north, x_east, x_down = rotation[:, 0]

    # Roll tips the camera's right axis out of the horizontal plane; the
    # heading is the azimuth that right axis is perpendicular to.
    roll = math.asin(max(-1.0, min(1.0, x_down)))
    yaw = math.atan2(-x_north, x_east)

    # Undo the roll (a rotation about the heading axis) to read the pitch off
    # the optical axis, which then lies in the vertical plane of the heading.
    axis = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    k = np.array([[0.0, -axis[2], axis[1]],
                  [axis[2], 0.0, -axis[0]],
                  [-axis[1], axis[0], 0.0]])
    undo = np.eye(3) + math.sin(-roll) * k + (1.0 - math.cos(-roll)) * (k @ k)
    optical = (undo @ rotation)[:, 2]
    pitch = math.atan2(-optical[2], optical[0] * math.cos(yaw) + optical[1] * math.sin(yaw))

    return math.degrees(yaw) % 360.0, math.degrees(pitch), math.degrees(roll)


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

def build_column_map(fieldnames: Sequence[str]) -> Dict[str, str]:
    """Map ADIAT's field names onto whatever headers this export used."""
    column_map = {}
    lower_fields = {}
    for name in fieldnames:
        if name is None:
            continue
        lower_fields.setdefault(name.lower().strip(), name)

    for expected, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias.lower() in lower_fields:
                column_map[expected] = lower_fields[alias.lower()]
                break

    return column_map


def _cell(row: dict, column: str) -> str:
    """A cell's trimmed text. A short row gives None for its missing cells;
    that reads as empty rather than crashing the rest of the file."""
    value = row.get(column)
    if value is None:
        return ''
    if isinstance(value, list):     # surplus cells of an over-long row
        return ''
    return str(value).strip()


def _number(row: dict, column_map: Dict[str, str], key: str) -> float:
    text = _cell(row, column_map[key])
    if not text:
        raise ValueError(f"missing {_COLUMN_LABELS.get(key, key)}")
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"{_COLUMN_LABELS.get(key, key)} '{text}' is not a number") from None
    if not math.isfinite(value):
        raise ValueError(f"{_COLUMN_LABELS.get(key, key)} '{text}' is not a number")
    return value


def _optional_number(row: dict, column_map: Dict[str, str], key: str) -> float:
    if key not in column_map:
        return 0.0
    try:
        value = float(_cell(row, column_map[key]))
    except ValueError:
        return 0.0
    return value if math.isfinite(value) else 0.0


def parse_wingtra_csv(file_path: str) -> Tuple[Dict[str, WingtraImageData], List[str]]:
    """Read a Wingtra geotags CSV.

    A row that cannot be used is reported and skipped rather than failing
    the file: one truncated line at the end of an export must not cost the
    operator the rest of the flight. A name that appears on more than one row
    is ambiguous - nothing says which row is right - so all its rows are
    skipped and reported.

    Returns:
        tuple: ``(data keyed by image filename, error strings)``. An empty
        dict beside a non-empty error list means the file was rejected
        outright: unreadable, no header, or a required column missing.
    """
    parsed_data: Dict[str, WingtraImageData] = {}
    errors: List[str] = []
    rows_by_name: Dict[str, List[int]] = {}

    try:
        with open(file_path, 'r', newline='', encoding='utf-8-sig') as handle:
            reader = csv.DictReader(handle)

            if not reader.fieldnames:
                return {}, ["CSV file has no header row"]

            column_map = build_column_map(reader.fieldnames)
            missing = [col for col in REQUIRED_COLUMNS if col not in column_map]
            if missing:
                return {}, [
                    f"Missing required columns: {', '.join(missing)}. Expected a WingtraHub "
                    f"geotags export (Pix4D format, WGS84 latitude/longitude, omega/phi/kappa)."]

            for row in reader:
                row_num = reader.line_num
                image_name = _cell(row, column_map['image'])
                if not image_name:
                    if any(_cell(row, column_map[col]) for col in REQUIRED_COLUMNS if col != 'image'):
                        errors.append(f"Row {row_num}: no image name")
                    continue

                rows_by_name.setdefault(image_name, []).append(row_num)
                try:
                    latitude = _number(row, column_map, 'latitude')
                    longitude = _number(row, column_map, 'longitude')
                    if not -90.0 <= latitude <= 90.0:
                        raise ValueError(f"latitude {latitude} is out of range")
                    if not -180.0 <= longitude <= 180.0:
                        raise ValueError(f"longitude {longitude} is out of range")
                    data = WingtraImageData(
                        image_name=image_name,
                        latitude=latitude,
                        longitude=longitude,
                        altitude_asl=_number(row, column_map, 'altitude'),
                        omega=_number(row, column_map, 'omega'),
                        phi=_number(row, column_map, 'phi'),
                        kappa=_number(row, column_map, 'kappa'),
                        # Accuracy columns are optional; a missing or
                        # unparseable one is not worth losing the row over.
                        accuracy_h=_optional_number(row, column_map, 'accuracy_h'),
                        accuracy_v=_optional_number(row, column_map, 'accuracy_v'),
                        row=row_num,
                    )
                except ValueError as e:
                    errors.append(f"Row {row_num} ({image_name}): {e}")
                    continue
                if image_name not in parsed_data:
                    parsed_data[image_name] = data

    except FileNotFoundError:
        return {}, [f"File not found: {file_path}"]
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        return {}, [f"Error reading CSV: {e}"]

    for name, row_nums in rows_by_name.items():
        if len(row_nums) > 1:
            parsed_data.pop(name, None)
            errors.append(
                f"{name} appears on rows {', '.join(str(n) for n in row_nums)}; "
                f"none of them was used")

    return parsed_data, errors


def read_csv_image_names(file_path: str) -> Optional[List[str]]:
    """The image-name column of a Wingtra-shaped CSV.

    Only the header and one column are looked at, so screening every CSV in
    a folder stays cheap; the full parse waits until the operator agrees to
    load the file.

    Returns:
        The image names, or None when the file is unreadable or lacks any
        column :func:`parse_wingtra_csv` requires.
    """
    try:
        with open(file_path, 'r', newline='', encoding='utf-8-sig') as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                return None
            column_map = build_column_map(reader.fieldnames)
            if any(col not in column_map for col in REQUIRED_COLUMNS):
                return None
            image_column = column_map['image']
            names = []
            for row in reader:
                name = _cell(row, image_column)
                if name:
                    names.append(name)
            return names
    except (OSError, UnicodeDecodeError, csv.Error):
        return None


# ---------------------------------------------------------------------------
# matching rows to images
# ---------------------------------------------------------------------------

def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def image_key(image: dict) -> Optional[str]:
    """The identity a geotag is matched to: the image's normalized path, or
    its name when it has no path. Two dicts for one file share a key."""
    path = image.get('path')
    if path:
        return _norm(path)
    name = image.get('name')
    return f"name:{name}" if name else None


def _image_file_name(image: dict) -> str:
    path = image.get('path')
    if path:
        # Either separator: a results file written on Windows and opened
        # elsewhere keeps its backslashes.
        return path.replace('\\', '/').rsplit('/', 1)[-1]
    return image.get('name') or ''


def _folder_rank(csv_folder: str, image: dict) -> int:
    path = image.get('path')
    if not path or not csv_folder:
        return _RANK_ELSEWHERE
    folder = os.path.dirname(_norm(path))
    if folder == csv_folder:
        return _RANK_SAME_FOLDER
    if os.path.dirname(folder) == csv_folder:
        return _RANK_CHILD_FOLDER
    if folder.startswith(csv_folder.rstrip(os.sep) + os.sep):
        return _RANK_DESCENDANT
    return _RANK_ELSEWHERE


class _ImageIndex:
    """Loaded images by file name, one entry per distinct file."""

    def __init__(self, images: Iterable[dict]):
        self.by_key: Dict[str, dict] = {}
        self.exact: Dict[str, List[str]] = {}
        self.folded: Dict[str, List[str]] = {}
        for image in images:
            key = image_key(image)
            if key is None or key in self.by_key:
                continue
            self.by_key[key] = image
            name = _image_file_name(image)
            if name:
                self.exact.setdefault(name, []).append(key)
                self.folded.setdefault(name.lower(), []).append(key)

    def match(self, csv_folder: str, name: str):
        """``(best key or None, rank, exact, ambiguous)`` for one CSV row name.

        Exact names first, then case-insensitive: the CSV and the image
        folder come from different tools and disagree on case often enough
        to matter, but an exact match must never lose to a case-folded one.
        Among same-named files the one closest to the CSV wins; a tie is
        ambiguous and matches nothing.
        """
        keys = self.exact.get(name)
        exact = True
        if not keys:
            keys = self.folded.get(name.lower())
            exact = False
        if not keys:
            return None, None, False, False
        ranked = sorted((_folder_rank(csv_folder, self.by_key[k]), k) for k in keys)
        best_rank = ranked[0][0]
        best = [k for rank, k in ranked if rank == best_rank]
        if len(best) > 1:
            return None, best_rank, exact, True
        return best[0], best_rank, exact, False


def _csv_folder(csv_path: Optional[str]) -> str:
    return os.path.dirname(_norm(csv_path)) if csv_path else ''


def assign_geotags(sources: Sequence[GeotagSource], images: Iterable[dict]) -> GeotagAssignment:
    """Pair CSV rows with loaded images, scoped by folder.

    File names repeat across flights (every Wingtra flight starts again at
    ``DSC00001.JPG``), so a name alone is not an identity. Each row goes to
    the same-named image closest to its CSV - same folder, then a direct
    subfolder, then anywhere below it - and a row two images claim equally
    is reported as ambiguous instead of being applied to the wrong flight.
    When several CSVs name one image, the closer CSV wins; on a tie, the
    earlier source.
    """
    index = _ImageIndex(images)
    assignment = GeotagAssignment()
    best: Dict[str, Tuple[int, int, int]] = {}

    for source_index, source in enumerate(sources):
        folder = _csv_folder(source.path)
        unmatched = []
        for name, data in source.rows.items():
            key, rank, exact, ambiguous = index.match(folder, name)
            if ambiguous:
                assignment.ambiguous.append(name)
                continue
            if key is None:
                unmatched.append(name)
                continue
            score = (rank, 0 if exact else 1, source_index)
            if key in best:
                assignment.superseded += 1
                if score >= best[key]:
                    continue
            best[key] = score
            assignment.matches[key] = (source.path, data)
        assignment.unmatched_csv[source.path] = unmatched

    for key, (path, _) in assignment.matches.items():
        assignment.per_source[path] = assignment.per_source.get(path, 0) + 1
    assignment.unmatched_images = sorted(
        _image_file_name(index.by_key[key]) for key in index.by_key
        if key not in assignment.matches)
    return assignment


def coverage_of(csv_path: str, names: Sequence[str], images: Iterable[dict]) -> frozenset:
    """The image keys a CSV naming *names* would be applied to."""
    index = _ImageIndex(images)
    folder = _csv_folder(csv_path)
    covered = set()
    for name in names:
        key, _, _, ambiguous = index.match(folder, name)
        if key is not None and not ambiguous:
            covered.add(key)
    return frozenset(covered)


# ---------------------------------------------------------------------------
# finding CSVs
# ---------------------------------------------------------------------------

def candidate_folders(image_paths: Sequence[str]) -> List[str]:
    """Where a geotags CSV for these images would plausibly be.

    Each source image's folder, then that folder's parent: WingtraHub exports
    the CSV beside the photos, but operators often move the photos into a
    subfolder before processing. Duplicates are dropped, first sighting kept.
    """
    folders = []
    seen = set()
    for image_path in image_paths:
        folder = os.path.dirname(os.path.abspath(image_path))
        for candidate in (folder, os.path.dirname(folder)):
            key = os.path.normcase(candidate)
            if candidate and key not in seen:
                seen.add(key)
                folders.append(candidate)
    return folders


def find_wingtra_csvs(image_paths: Sequence[str],
                      image_names: Optional[Sequence[str]] = None) -> List[WingtraCsvCandidate]:
    """Geotags CSVs near the source imagery that name the loaded results.

    A CSV qualifies only when it has every required Wingtra column *and*
    would be applied to at least one result image (matched by name and
    folder, as :func:`assign_geotags` does), so an unrelated CSV in the same
    folder is never offered.

    Args:
        image_paths: Full paths of the result images' source files.
        image_names: Unused; kept for callers written against the old
            name-only matching.

    Returns:
        Candidates, the one covering the most result images first.
    """
    images = [{'path': path} for path in image_paths if path]
    candidates = []
    seen = set()
    for folder in candidate_folders(image_paths):
        try:
            entries = sorted(os.listdir(folder))
        except OSError:
            continue
        for entry in entries:
            if not entry.lower().endswith('.csv'):
                continue
            path = os.path.join(folder, entry)
            key = _norm(path)
            if key in seen or not os.path.isfile(path):
                continue
            seen.add(key)

            names = read_csv_image_names(path)
            if not names:
                continue
            covered = coverage_of(path, names, images)
            if covered:
                candidates.append(WingtraCsvCandidate(
                    path=path, row_count=len(names), matched_count=len(covered),
                    covered=covered))

    candidates.sort(key=lambda c: (-c.matched_count, c.path.lower()))
    return candidates


def plan_geotag_csvs(candidates: Sequence[WingtraCsvCandidate]
                     ) -> Tuple[List[WingtraCsvCandidate], List[WingtraCsvCandidate]]:
    """Split candidates into the set to load together and the alternatives.

    Candidates covering disjoint images are separate flights and load
    together. One that overlaps an already chosen, larger candidate is an
    alternative for the same images (a re-export, a copy) and needs the
    operator to choose; unattended callers keep the larger.

    Returns:
        tuple: ``(selected, alternatives)``, both largest first.
    """
    selected: List[WingtraCsvCandidate] = []
    alternatives: List[WingtraCsvCandidate] = []
    taken = set()
    for candidate in sorted(candidates, key=lambda c: (-c.matched_count, c.path.lower())):
        if taken & candidate.covered:
            alternatives.append(candidate)
            continue
        selected.append(candidate)
        taken |= candidate.covered
    return selected, alternatives


def is_wingtra_image(image_path: str) -> bool:
    """True when the image's EXIF Make says it came from a Wingtra payload."""
    try:
        with Image.open(image_path) as image:
            make = image.getexif().get(_EXIF_MAKE_TAG)
    except Exception:  # noqa: BLE001 - unreadable just means "not known to be Wingtra"
        return False
    if isinstance(make, bytes):
        make = make.decode('utf-8', errors='ignore')
    if not make:
        return False
    return make.strip().rstrip('\x00').upper() == WINGTRA_MAKE


def image_needs_geotags(image_path: str) -> bool:
    """True when this image cannot be oriented or sized from its own metadata.

    A Wingtra payload always qualifies. Any other image qualifies only when
    it lacks a heading or a height of its own: a DJI frame carries both, and
    a CSV beside it that happens to share file names must not be offered as
    a replacement for them.
    """
    if is_wingtra_image(image_path):
        return True
    try:
        # Imported here: ImageService pulls in pandas/cv2, and the parser
        # and matcher above are useful without them.
        from core.services.image.ImageService import ImageService
        from helpers.MetaDataHelper import MetaDataHelper
        service = ImageService(image_path, exif_data=MetaDataHelper.get_exif_data_piexif(image_path),
                               xmp_data=MetaDataHelper.get_xmp_data_direct(image_path),
                               defer_load=True)
        has_yaw = service.get_camera_yaw() is not None
        has_altitude = service.get_relative_altitude('m') is not None
    except Exception:  # noqa: BLE001 - unreadable metadata is no metadata
        return True
    return not (has_yaw and has_altitude)


def imagery_needs_geotags(image_paths: Sequence[str], sample: int = GEOTAG_GATE_SAMPLE) -> bool:
    """True when this imagery needs geotags (see :func:`image_needs_geotags`).

    The first readable image of each folder is checked, up to *sample*
    folders: a flight's frames share a camera, and flights usually have a
    folder each. Gates *unprompted* discovery only; the operator can always
    load a CSV by hand.
    """
    checked_folders = set()
    for path in image_paths:
        if len(checked_folders) >= sample:
            break
        if not path or not os.path.isfile(path):
            continue
        folder = os.path.dirname(_norm(path))
        if folder in checked_folders:
            continue
        checked_folders.add(folder)
        if image_needs_geotags(path):
            return True
    return False


# ---------------------------------------------------------------------------
# AGL
# ---------------------------------------------------------------------------

def _build_terrain_service(logger=None) -> Optional[TerrainService]:
    """A terrain service of the calling thread's own, or None when one cannot
    be built.

    For :func:`attach_geotags`, which may run off the UI thread: the shared
    service (:func:`get_terrain_service`) belongs to the UI thread. Built per
    call, it reads the provider and the Offline Only preference as they are
    now; built without PROJ's geoid, which changes PROJ state process-wide -
    the caller takes the undulation from :mod:`GeoidGrid` instead.
    """
    try:
        return TerrainService(enable_geoid=False, settings_service=SettingsService())
    except Exception as e:  # noqa: BLE001 - terrain is optional
        (logger or LoggerService()).warning(f"Wingtra AGL: could not initialize terrain service: {e}")
        return None


def compute_agl(image_data: Union[Dict[str, WingtraImageData], Iterable[WingtraImageData]],
                terrain_service=None, logger=None, use_terrain: bool = True,
                progress: Optional[Callable[[int, int], None]] = None,
                cancelled: Optional[Callable[[], bool]] = None,
                offline_only: bool = False,
                geoid: Optional[Callable[[float, float], Optional[float]]] = None) -> int:
    """Fill in each row's AGL from the terrain beneath it, in place.

    ``AGL = h - N - DEM``: the CSV's ellipsoidal height, less the geoid
    undulation, less the orthometric terrain elevation. Each row is reset
    first, so recomputing never leaves a stale value behind. A row gets no
    AGL - with the reason in ``agl_issue`` - when the DEM cannot answer for
    it, when the geoid is unavailable (an uncorrected difference is wrong by
    tens of metres), or when the result is implausible for a flight.

    Args:
        image_data: Rows to annotate, as a dict or any iterable.
        terrain_service: The terrain service to read; the viewer's shared one
            (:func:`get_terrain_service`) when None, which belongs to the UI
            thread - any other thread passes its own.
        logger: Optional logger.
        use_terrain: The operator's "use terrain elevation" preference. When
            off, no lookups are made.
        progress: Called with ``(done, total)`` after each lookup.
        cancelled: Polled before each lookup; when it returns True the
            remaining rows are marked cancelled.
        offline_only: Read the DEM cache-only. For the UI thread, once a
            worker has downloaded what the frames need
            (:func:`terrain_points`): the arithmetic still happens here,
            because the geoid it needs is PROJ state the UI thread owns.
        geoid: ``(lat, lon) -> undulation or None``, for a terrain service
            built without the geoid - off the UI thread, where PROJ must not
            be used (:func:`GeoidGrid.get_undulation`). The terrain
            service's own undulation is preferred when it gives one.

    Returns:
        int: How many rows got an AGL.
    """
    rows = list(image_data.values()) if isinstance(image_data, dict) else list(image_data)
    for data in rows:
        data.altitude_agl = None
        data.agl_issue = None
        data.rejected_agl = None
    if not rows:
        return 0

    if not use_terrain:
        for data in rows:
            data.agl_issue = AGL_TERRAIN_DISABLED
        return 0

    logger = logger or LoggerService()
    terrain = terrain_service if terrain_service is not None else get_terrain_service(logger)
    if terrain is None:
        for data in rows:
            data.agl_issue = AGL_NO_TERRAIN
        return 0

    computed = 0
    total = len(rows)
    for done, data in enumerate(rows):
        if cancelled is not None and cancelled():
            for remaining in rows[done:]:
                remaining.agl_issue = AGL_CANCELLED
            break
        try:
            result = (terrain.get_elevation(data.latitude, data.longitude, offline_only=True)
                      if offline_only else terrain.get_elevation(data.latitude, data.longitude))
        except Exception as e:  # noqa: BLE001 - one failed lookup costs one image
            logger.warning(f"Wingtra AGL: terrain lookup failed for {data.image_name}: {e}")
            result = None

        undulation = None
        if result is not None and result.source == 'terrain' and result.elevation_m is not None:
            undulation = result.geoid_undulation_m
            if undulation is None and geoid is not None:
                undulation = geoid(data.latitude, data.longitude)

        if result is None or result.source != 'terrain' or result.elevation_m is None:
            data.agl_issue = AGL_NO_TERRAIN
        elif undulation is None:
            data.agl_issue = AGL_NO_GEOID
        else:
            agl = data.altitude_asl - undulation - result.elevation_m
            if MIN_PLAUSIBLE_AGL_M <= agl <= MAX_PLAUSIBLE_AGL_M:
                data.altitude_agl = agl
                computed += 1
            else:
                data.agl_issue = AGL_IMPLAUSIBLE
                data.rejected_agl = agl
        if progress is not None:
            progress(done + 1, total)

    return computed


def summarize_agl(rows: Iterable[WingtraImageData]) -> AglSummary:
    """Counts, range and failure reasons for a set of rows after :func:`compute_agl`."""
    summary = AglSummary()
    for data in rows:
        if data.altitude_agl is not None:
            summary.computed += 1
            summary.min_m = data.altitude_agl if summary.min_m is None else min(summary.min_m, data.altitude_agl)
            summary.max_m = data.altitude_agl if summary.max_m is None else max(summary.max_m, data.altitude_agl)
        else:
            issue = data.agl_issue or AGL_NO_TERRAIN
            summary.issues[issue] = summary.issues.get(issue, 0) + 1
    return summary


def terrain_points(image_data: Union[Dict[str, WingtraImageData], Iterable[WingtraImageData]],
                   missing_only: bool = False) -> List[Tuple[float, float]]:
    """Where :func:`compute_agl` reads the DEM: beneath each frame.

    Args:
        image_data: The geotags rows.
        missing_only: Only the frames with no AGL yet - after a cache-only
            :func:`compute_agl`, the ones whose DEM data is not on disk.

    Returns:
        (lat, lon) per row, for a worker to download before the UI thread
        computes cache-only (``compute_agl(..., offline_only=True)``).
    """
    rows = image_data.values() if isinstance(image_data, dict) else image_data
    return [(data.latitude, data.longitude) for data in rows
            if not missing_only or data.altitude_agl is None]


# ---------------------------------------------------------------------------
# applying to image dicts
# ---------------------------------------------------------------------------

def apply_geotag(image: dict, data: WingtraImageData):
    """Write one geotags row into an image dict, in the fields every consumer
    reads: ``bearing`` plus the geotag pitch and roll (rotation, footprints,
    AOI positions, via ``ImageService.pose_kwargs``) and ``wingtra_agl_ft``
    (GSD and AOI positions, via :func:`resolve_altitude_ft`).

    The values it replaces are saved the first time, so
    :func:`clear_geotag` restores the results file's own. Applying again
    replaces everything, including clearing an AGL the new row lacks.
    """
    if _SAVED_KEY not in image:
        image[_SAVED_KEY] = {key: image[key] for key in _RESTORED_KEYS if key in image}
    yaw, pitch, roll = opk_to_camera_pose(data.omega, data.phi, data.kappa)
    image['bearing'] = yaw
    image['bearing_quality'] = BEARING_QUALITY_MEASURED
    image[GEOTAG_PITCH_KEY] = pitch
    image[GEOTAG_ROLL_KEY] = roll
    if data.altitude_agl is not None:
        image[WINGTRA_AGL_KEY] = data.altitude_agl * METERS_TO_FEET
    else:
        image.pop(WINGTRA_AGL_KEY, None)


def clear_geotag(image: dict) -> bool:
    """Undo :func:`apply_geotag`. Returns True when there was one to undo."""
    saved = image.pop(_SAVED_KEY, None)
    image.pop(GEOTAG_PITCH_KEY, None)
    image.pop(GEOTAG_ROLL_KEY, None)
    image.pop(WINGTRA_AGL_KEY, None)
    if saved is None:
        return False
    for key in _RESTORED_KEYS:
        if key in saved:
            image[key] = saved[key]
        else:
            image.pop(key, None)
    return True


def has_geotag(image: dict) -> bool:
    return _SAVED_KEY in image


def apply_assignment(images: Iterable[dict], assignment: GeotagAssignment) -> int:
    """Apply *assignment* to every dict, clearing the geotag of each image it
    does not cover. Returns how many dicts carry a geotag afterwards."""
    applied = 0
    for image in images:
        key = image_key(image)
        match = assignment.matches.get(key) if key is not None else None
        if match is None:
            clear_geotag(image)
        else:
            apply_geotag(image, match[1])
            applied += 1
    return applied


def build_load_report(assignment: GeotagAssignment, sources: Sequence[GeotagSource],
                      results: Iterable[dict], errors: Sequence[str],
                      replaced: Sequence[str] = ()) -> GeotagLoadReport:
    """Summarize *assignment* against the results the operator is looking at.

    Args:
        assignment: From :func:`assign_geotags` over results and other frames.
        sources: The CSVs it was built from.
        results: The result image dicts (the viewer's ``images``).
        errors: Row errors from parsing.
        replaced: Paths of earlier CSVs these replace.
    """
    result_keys = {key for key in (image_key(image) for image in results) if key}
    matched_results = sum(1 for key in assignment.matches if key in result_keys)
    return GeotagLoadReport(
        files=[source.path for source in sources],
        result_count=len(result_keys),
        matched_results=matched_results,
        matched_source_only=len(assignment.matches) - matched_results,
        unmatched_results=len(result_keys) - matched_results,
        unmatched_csv=sum(len(names) for names in assignment.unmatched_csv.values()),
        ambiguous=len(assignment.ambiguous),
        errors=list(errors),
        replaced_files=list(replaced),
        agl=summarize_agl(assignment.rows()),
    )


# ---------------------------------------------------------------------------
# links persisted in ADIAT_Data.xml
# ---------------------------------------------------------------------------

def link_csv_paths(link: Optional[dict]) -> List[str]:
    """The CSV paths of a geotags link, old (single path) or new (list) form."""
    if not link:
        return []
    paths = [p for p in (link.get('csv_paths') or []) if p]
    if not paths and link.get('csv_path'):
        paths = [link['csv_path']]
    return paths


def merge_geotag_links(links: Iterable[Optional[dict]]) -> Optional[dict]:
    """One link for several copies of the same results (combined reviews).

    Any copy that loaded geotags wins, with the union of their CSVs; a
    decline stands only when no copy loaded any; no link at all is None.
    """
    loaded_paths: List[str] = []
    seen = set()
    declined = False
    for link in links:
        if not link:
            continue
        status = link.get('status')
        if status == GEOTAGS_LOADED:
            for path in link_csv_paths(link):
                key = os.path.normcase(path)
                if key not in seen:
                    seen.add(key)
                    loaded_paths.append(path)
        elif status == GEOTAGS_DECLINED:
            declined = True
    if loaded_paths:
        return {'status': GEOTAGS_LOADED, 'csv_path': loaded_paths[0], 'csv_paths': loaded_paths}
    if declined:
        return {'status': GEOTAGS_DECLINED, 'csv_path': '', 'csv_paths': []}
    return None


def resolve_geotags_csvs(link: Optional[dict], images: Sequence[dict],
                         logger=None) -> List[str]:
    """The geotags CSVs a results file should use, decided without asking.

    The viewer's order (``WingtraDataController.auto_load_on_open``) minus
    its prompts, for exports that never open a viewer: an operator's decline
    stands; CSVs they loaded are used while they are still there; otherwise
    the CSVs beside the images that the viewer would offer - and only for
    imagery that needs them.

    Returns:
        CSV paths, possibly empty.
    """
    if link is not None:
        if link.get('status') == GEOTAGS_DECLINED:
            return []
        if link.get('status') == GEOTAGS_LOADED:
            linked = link_csv_paths(link)
            present = [path for path in linked if os.path.isfile(path)]
            if len(present) < len(linked):
                (logger or LoggerService()).warning(
                    "Wingtra geotags: linked CSV(s) missing: "
                    + ", ".join(p for p in linked if p not in present))
            if present:
                return present
        # Linked CSVs that have all moved fall through to a fresh search.
    image_paths = [image['path'] for image in images if image.get('path')]
    if not image_paths or not imagery_needs_geotags(image_paths):
        return []
    selected, _ = plan_geotag_csvs(find_wingtra_csvs(image_paths))
    return [candidate.path for candidate in selected]


def load_sources(csv_paths: Sequence[str], logger=None) -> Tuple[List[GeotagSource], List[str]]:
    """Parse each CSV. Returns the usable sources and every error, prefixed
    with its file name."""
    sources = []
    errors = []
    for path in csv_paths:
        rows, row_errors = parse_wingtra_csv(path)
        name = os.path.basename(path)
        errors.extend(f"{name}: {error}" for error in row_errors)
        if rows:
            sources.append(GeotagSource(path=path, rows=rows))
        elif logger is not None:
            logger.warning(f"Wingtra geotags {path} not usable: {'; '.join(row_errors) or 'no rows'}")
    return sources, errors


def attach_geotags(images: Sequence[dict], link: Optional[dict],
                   terrain_service=None, logger=None, use_terrain: bool = True,
                   geoid=None) -> List[str]:
    """Apply a results file's Wingtra geotags to its image dicts, unprompted.

    Wingtra imagery carries no altitude or heading of its own; the viewer
    reads both from the geotags CSV when the results open. A collation of
    several results files never opens a viewer, so without this its Wingtra
    AOIs had no position but the camera's and its report had no GSD.

    A terrain failure costs only the AGL: headings and tilt are applied
    regardless.

    It runs on a collation's worker thread, so the geoid the AGL needs is
    not read through PROJ: GeoidService switches PROJ state process-wide,
    and a pyproj transform on a worker beside the UI thread's own crashed a
    real session (see TelemetryEnrichmentService._build_terrain_service).
    The terrain service is built without it, and the undulation comes from
    the bundled EGM96 grid read directly (:mod:`GeoidGrid`), which agrees
    with PROJ to floating-point precision.

    Args:
        images: Result image dicts, updated in place.
        link: ``XmlService.get_wingtra_geotags()`` for the results (or a
            :func:`merge_geotag_links` of several), or None.
        terrain_service: For the AGL lookups; one is built on the calling
            thread, without the geoid, when None. Never the viewer's shared
            one from another thread - its geoid transformer is PROJ state,
            and PROJ contexts are thread-affine (see
            TelemetryEnrichmentService).
        logger: Optional logger.
        use_terrain: The operator's "use terrain elevation" preference.
        geoid: ``(lat, lon) -> undulation or None``; the bundled grid
            (:func:`GeoidGrid.get_undulation`) when None.

    Returns:
        The CSVs applied (each matched at least one image); empty when none.
    """
    logger = logger or LoggerService()
    csv_paths = resolve_geotags_csvs(link, images, logger=logger)
    if not csv_paths:
        return []

    sources, errors = load_sources(csv_paths, logger=logger)
    if errors:
        # The viewer reports these to the operator; nobody sees this path,
        # and a truncated last line must not cost the flight.
        logger.warning(f"Wingtra geotags: rows skipped:\n{summarize_errors(errors)}")
    if not sources:
        return []
    assignment = assign_geotags(sources, images)
    if not assignment.matches:
        return []
    if assignment.ambiguous:
        logger.warning(f"Wingtra geotags: {len(assignment.ambiguous)} row(s) name several "
                       f"images equally well and were not applied")

    rows = assignment.rows()
    if terrain_service is None and use_terrain:
        # Built here, on the calling thread, which need not be the UI thread
        # whose shared service compute_agl would otherwise read.
        terrain_service = _build_terrain_service(logger)
    try:
        if use_terrain and terrain_service is None:
            for data in rows:
                data.altitude_agl = None
                data.agl_issue = AGL_NO_TERRAIN
            computed = 0
        else:
            computed = compute_agl(rows, terrain_service=terrain_service, logger=logger,
                                   use_terrain=use_terrain, geoid=geoid or GeoidGrid.get_undulation)
    except Exception as e:  # noqa: BLE001 - headings must survive a terrain failure
        logger.warning(f"Wingtra geotags: AGL not computed: {e}")
        for data in rows:
            data.altitude_agl = None
        computed = 0

    apply_assignment(images, assignment)
    applied = [path for path in csv_paths if assignment.per_source.get(path)]
    logger.info(
        f"Wingtra geotags {', '.join(applied)} applied: {len(assignment.matches)} images matched, "
        f"{computed} AGL computed")
    return applied


def summarize_errors(errors: Sequence[str],
                     limit: int = MAX_REPORTED_ERRORS) -> str:
    """Render parse errors for display, capped so the dialog stays readable."""
    text = "\n".join(errors[:limit])
    if len(errors) > limit:
        text += f"\n... and {len(errors) - limit} more errors"
    return text
