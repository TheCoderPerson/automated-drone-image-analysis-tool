"""scripts/wingtra_csv_to_exif.py - embedding Wingtra geotags into JPEGs.

The script reuses WingtraDataService for reading, matching and altitude, so
these tests pin what is specific to it: what is (and is not) written, that
ADIAT reads the result back, and that the originals are only touched when
asked.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import piexif
import pytest
from PIL import Image

from core.services.image.ImageService import ImageService
from core.services.image.WingtraDataService import WingtraImageData, opk_to_camera_pose
from helpers.FormatHelper import FormatHelper

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT_PATH = REPO_ROOT / 'scripts' / 'wingtra_csv_to_exif.py'

HEADER = (
    "# image name,latitude [decimal degrees],longitude [decimal degrees],"
    "altitude [meter],omega [degrees],phi [degrees],kappa [degrees],"
    "accuracy horizontal [meter],accuracy vertical [meter]"
)


@pytest.fixture(scope='module')
def script():
    spec = importlib.util.spec_from_file_location('wingtra_csv_to_exif', SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Terrain:
    def __init__(self, elevation_m=100.0, geoid_m=-26.0):
        self.elevation_m = elevation_m
        self.geoid_m = geoid_m

    def get_elevation(self, lat, lon):
        return SimpleNamespace(elevation_m=self.elevation_m, geoid_undulation_m=self.geoid_m, source='terrain')

    def get_geoid_undulation(self, lat, lon):
        return self.geoid_m


def _jpeg(path, make=b'SONY', model=b'ILCE-7RM4'):
    exif = piexif.dump({'0th': {piexif.ImageIFD.Make: make, piexif.ImageIFD.Model: model},
                        'Exif': {}, 'GPS': {}, '1st': {}})
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(str(path), exif=exif)
    return str(path)


def _flight(tmp_path, *rows):
    images = tmp_path / "images"
    images.mkdir()
    csv_path = tmp_path / "geotags.csv"
    csv_path.write_text("\n".join([HEADER, *rows]) + "\n")
    return images, csv_path


def _row(name, lat=30.25, lon=-97.75, alt=500.0, omega=2.0, phi=-1.5, kappa=90.0):
    return f"{name},{lat},{lon},{alt},{omega},{phi},{kappa},0.02,0.03"


# ---------------------------------------------------------------------------
# arguments
# ---------------------------------------------------------------------------

def test_the_originals_are_never_modified_by_default(script):
    """The old script rewrote the originals unless told otherwise."""
    with pytest.raises(SystemExit):
        script.build_parser().parse_args(['g.csv', 'images'])


def test_output_dir_and_in_place_exclude_each_other(script):
    with pytest.raises(SystemExit):
        script.build_parser().parse_args(['g.csv', 'images', '--in-place', '--output-dir', 'out'])


def test_the_two_agl_sources_exclude_each_other(script):
    """--agl used to silently override --terrain-agl."""
    with pytest.raises(SystemExit):
        script.build_parser().parse_args(['g.csv', 'images', '--in-place', '--agl', '90', '--terrain-agl'])


# ---------------------------------------------------------------------------
# what is written
# ---------------------------------------------------------------------------

def _plan(script, **kwargs):
    data = WingtraImageData("A.JPG", 30.0, -97.0, 500.0, 2.0, -1.5, 90.0, 0, 0)
    yaw, pitch, roll = opk_to_camera_pose(2.0, -1.5, 90.0)
    return script.ImagePlan("/x/A.JPG", data, yaw, pitch, roll, **kwargs)


def test_the_pose_is_the_full_opk_conversion(script, tmp_path):
    """The old script wrote phi - 90 as pitch and omega as roll, which is
    only right for a camera pointing exactly north."""
    images, csv_path = _flight(tmp_path, _row("A.JPG"))
    _jpeg(images / "A.JPG")

    plans, unmatched, _ = script.plan_images(
        script.parse_wingtra_csv(str(csv_path))[0], str(csv_path), script.list_images(str(images)))

    (plan,) = plans
    assert (plan.yaw, plan.pitch, plan.roll) == pytest.approx(opk_to_camera_pose(2.0, -1.5, 90.0))
    assert unmatched == []


def test_no_flight_attitude_and_no_make_is_written(script):
    """The camera's pose is not the aircraft's attitude, and overwriting Make
    with DJI broke the sensor lookup ADIAT sizes GSD with."""
    tags = [tag for _, tag, _ in script.xmp_fields(_plan(script))]

    assert tags == ["GimbalYawDegree", "GimbalPitchDegree", "GimbalRollDegree"]


def test_an_agl_carries_the_terrain_marker(script):
    """Unmarked, ADIAT reads RelativeAltitude as height above takeoff."""
    fields = {tag: value for _, tag, value in script.xmp_fields(_plan(script, agl_m=95.0))}

    assert float(fields["RelativeAltitude"]) == pytest.approx(95.0)
    assert fields["AltitudeType"] == "terrain"


def test_sea_level_altitude_is_written_only_when_converted(script):
    without = script.gps_ifd_updates(_plan(script))
    with_geoid = script.gps_ifd_updates(_plan(script, orthometric_m=526.0))

    assert piexif.GPSIFD.GPSAltitude not in without
    assert with_geoid[piexif.GPSIFD.GPSAltitude] == (526000, 1000)
    assert with_geoid[piexif.GPSIFD.GPSAltitudeRef] == 0


def test_the_orthometric_height_takes_off_the_geoid(script):
    data = WingtraImageData("A.JPG", 30.0, -97.0, 500.0, 0, 0, 0, 0, 0)

    assert script.orthometric_height(data, _Terrain(geoid_m=-26.0)) == pytest.approx(526.0)
    assert script.orthometric_height(data, _Terrain(geoid_m=None)) is None
    assert script.orthometric_height(data, None) is None


def test_the_terrain_agl_comes_from_the_service(script, tmp_path):
    """The old copy clamped to 1 m and skipped a missing geoid silently."""
    images, csv_path = _flight(tmp_path, _row("A.JPG", alt=500.0), _row("B.JPG", alt=75.0))
    _jpeg(images / "A.JPG")
    _jpeg(images / "B.JPG")

    plans, _, notes = script.plan_images(
        script.parse_wingtra_csv(str(csv_path))[0], str(csv_path), script.list_images(str(images)),
        terrain_service=_Terrain(elevation_m=100.0, geoid_m=-26.0), terrain_agl=True)

    by_name = {Path(plan.source_path).name: plan for plan in plans}
    assert by_name["A.JPG"].agl_m == pytest.approx(426.0)
    # 75 + 26 - 100 = 1 m: implausible for a flight, so no AGL rather than 1 m.
    assert by_name["B.JPG"].agl_m is None
    assert any("AGL computed for" in note for note in notes)


# ---------------------------------------------------------------------------
# end to end
# ---------------------------------------------------------------------------

def test_copies_are_written_and_read_back_by_adiat(script, tmp_path, monkeypatch):
    images, csv_path = _flight(tmp_path, _row("A.JPG"), _row("MISSING.JPG"))
    original = _jpeg(images / "A.JPG")
    original_bytes = Path(original).read_bytes()
    monkeypatch.setattr(script, 'build_terrain_service', lambda: _Terrain(elevation_m=100.0, geoid_m=-26.0))
    out = tmp_path / "out"

    code = script.run([str(csv_path), str(images), '--output-dir', str(out), '--terrain-agl'])

    assert code == 0
    assert Path(original).read_bytes() == original_bytes
    service = ImageService(str(out / "A.JPG"), defer_load=True)
    yaw, pitch, roll = opk_to_camera_pose(2.0, -1.5, 90.0)
    assert service.get_camera_yaw() == pytest.approx(yaw, abs=1e-3)
    assert service.get_camera_pitch() == pytest.approx(pitch, abs=1e-3)
    assert service.get_gimbal_roll() == pytest.approx(roll, abs=1e-3)
    assert service.get_relative_altitude('m') == pytest.approx(426.0, abs=1e-3)
    assert service.get_altitude_reference() == FormatHelper.ALTITUDE_REFERENCE_TERRAIN
    assert service.get_asl_altitude('m') == pytest.approx(526.0, abs=1e-3)
    exif = piexif.load(str(out / "A.JPG"))
    assert exif['0th'][piexif.ImageIFD.Make] == b'SONY'
    assert exif['GPS'][piexif.GPSIFD.GPSLatitudeRef] == b'N'
    assert exif['GPS'][piexif.GPSIFD.GPSLongitudeRef] == b'W'


def test_without_a_geoid_the_cameras_altitude_stays(script, tmp_path, monkeypatch):
    images, csv_path = _flight(tmp_path, _row("A.JPG"))
    _jpeg(images / "A.JPG")
    monkeypatch.setattr(script, 'build_terrain_service', lambda: None)

    assert script.run([str(csv_path), str(images), '--in-place']) == 0

    exif = piexif.load(str(images / "A.JPG"))
    assert piexif.GPSIFD.GPSAltitude not in exif['GPS']
    service = ImageService(str(images / "A.JPG"), defer_load=True)
    assert service.get_camera_yaw() is not None
    assert service.get_relative_altitude('m') is None


def test_other_formats_are_reported_not_written(script, tmp_path, monkeypatch, capsys):
    images, csv_path = _flight(tmp_path, _row("A.TIF"))
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(str(images / "A.TIF"))
    before = (images / "A.TIF").read_bytes()
    monkeypatch.setattr(script, 'build_terrain_service', lambda: None)

    assert script.run([str(csv_path), str(images), '--in-place']) == 0

    assert (images / "A.TIF").read_bytes() == before
    assert "only JPEG files are written" in capsys.readouterr().out


def test_the_image_folder_is_not_an_output_dir(script, tmp_path):
    images, csv_path = _flight(tmp_path, _row("A.JPG"))
    _jpeg(images / "A.JPG")

    assert script.run([str(csv_path), str(images), '--output-dir', str(images)]) == 1
