"""WALDO altitude in the geometry chains.

Two regressions:

* the pre-pass stamps an ORTHOMETRIC ``AbsoluteAltitude`` and
  ``get_asl_altitude`` returns it for WALDO imagery, but the AOI / FOV /
  neighbour chains treat their ASL input as ellipsoidal and subtract the
  geoid - a second time. Geometry now reads the raw GPS altitude.
* a WALDO ``RelativeAltitude`` is height above TERRAIN; the takeoff anchor
  read it as ATO, so a low pass over high ground was taken as a near-ground
  launch frame and ``anchor + AGL`` added the relief twice.
"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from core.services.coverage.CoveragePodService import CoveragePodService
from core.services.image import AltitudeAnchorService as anchor_mod
from core.services.image import AOIService as aoi_mod
from core.services.image.AltitudeAnchorService import (
    REASON_INSUFFICIENT,
    AltitudeAnchorService,
    clear_mission,
    mission_anchor_elevation,
    set_mission_images,
    xmp_agl_is_terrain,
)
from core.services.image.FrameGeometry import FrameGeometry
from core.services.image.ImageService import ImageService
from core.services.waldo import WaldoMetadataService
from tests.core.services.waldo.waldo_fixtures import DRONE_DJI_NS, FlatTerrain, make_jpeg

LAT, LON, N, DEM = 39.0, -120.0, -30.0, 1000.0
INTRINSICS = {'focal_length_mm': 50.0, 'sensor_width_mm': 36.0, 'sensor_height_mm': 24.0}


@pytest.fixture(autouse=True)
def clean_registry():
    clear_mission()
    yield
    clear_mission()


def _stamped_waldo(tmp_path, name="0_000_00_001.jpg", true_agl=1500.0, lat=LAT, lon=LON,
                   when="2026:07:23 10:00:00", write_marker=True):
    """A WALDO JPEG stamped exactly as the pre-pass stamps it."""
    h = DEM + true_agl + N        # ellipsoidal GPS altitude
    path = make_jpeg(tmp_path / name, lat, lon, h, when=when)
    terrain = FlatTerrain(DEM, N)
    agl, ortho = WaldoMetadataService(terrain_service=terrain).compute_relative_altitude_m(lat, lon, h)
    angles = WaldoMetadataService.compute_optical_axis_angles(0.0, 0)
    WaldoMetadataService._write_synthesised_xmp(path, angles, 0.0, agl, ortho)
    if not write_marker:
        from helpers.MetaDataHelper import MetaDataHelper
        MetaDataHelper.add_xmp_fields(path, [(DRONE_DJI_NS, "AltitudeType", None)])
        xmp = MetaDataHelper.get_xmp_data_merged(path)
        assert 'AltitudeType' not in xmp and 'drone-dji:AltitudeType' not in xmp
    return path, h, terrain


# ---------------------------------------------------------------------------
# #3 - one geoid subtraction
# ---------------------------------------------------------------------------

def test_gps_altitude_is_raw_while_asl_is_the_orthometric_stamp(tmp_path):
    path, h, _terrain = _stamped_waldo(tmp_path)
    svc = ImageService(path, defer_load=True)
    assert svc.get_gps_altitude('m') == pytest.approx(h, abs=0.01)
    assert svc.get_asl_altitude('m') == pytest.approx(DEM + 1500.0, abs=0.01)


def test_frame_geometry_carries_the_raw_gps_altitude(tmp_path):
    path, h, _terrain = _stamped_waldo(tmp_path)
    svc = ImageService(path, defer_load=True)
    svc.get_camera_intrinsics = lambda: dict(INTRINSICS)
    fg = svc.get_frame_geometry()
    assert fg.asl_alt_m == pytest.approx(h, abs=0.01)


def test_waldo_aoi_geolocation_subtracts_the_geoid_once(tmp_path, monkeypatch):
    path, _h, terrain = _stamped_waldo(tmp_path)
    svc = ImageService(path, defer_load=True)
    svc.get_camera_intrinsics = lambda: dict(INTRINSICS)
    monkeypatch.setattr(aoi_mod, '_get_terrain_service', lambda: terrain)
    monkeypatch.setattr(anchor_mod, 'mission_anchor_elevation', lambda **k: None)

    service = aoi_mod.AOIService({'path': path}, image_service=svc)
    w, h_px = svc.get_image_size()
    result = service.estimate_aoi_gps({'path': path}, {'center': (w // 2, h_px // 2)},
                                      use_terrain=True)
    # 1500 m true AGL; subtracting N twice gave 1530 m.
    assert result.effective_agl_m == pytest.approx(1500.0, abs=0.5)


def test_waldo_projection_context_subtracts_the_geoid_once(tmp_path, monkeypatch):
    path, _h, terrain = _stamped_waldo(tmp_path)
    svc = ImageService(path, defer_load=True)
    svc.get_camera_intrinsics = lambda: dict(INTRINSICS)
    terrain.enabled = True
    monkeypatch.setattr(anchor_mod, 'mission_anchor_elevation', lambda **k: None)
    monkeypatch.setattr("core.services.terrain.TerrainService", lambda *a, **k: terrain)
    ctx = svc._get_projection_context()
    assert ctx['drone_absolute_elev_m'] == pytest.approx(DEM + 1500.0, abs=0.5)


# ---------------------------------------------------------------------------
# #16 - a terrain AGL is never ATO for the anchor
# ---------------------------------------------------------------------------

def test_image_service_terrain_predicate(tmp_path):
    marked, _h, _t = _stamped_waldo(tmp_path, name="0_a.jpg")
    pre_marker, _h, _t = _stamped_waldo(tmp_path, name="0_b.jpg", write_marker=False)
    plain = make_jpeg(tmp_path / "DJI_0001.JPG", LAT, LON, 400.0, make=b"DJI")
    assert ImageService(marked, defer_load=True).agl_is_terrain_referenced() is True
    # v9 stamps predate the AltitudeType marker; still a terrain AGL.
    assert ImageService(pre_marker, defer_load=True).agl_is_terrain_referenced() is True
    assert ImageService(plain, defer_load=True).agl_is_terrain_referenced() is False


def test_xmp_agl_is_terrain():
    assert xmp_agl_is_terrain({'AltitudeType': 'terrain'})
    assert xmp_agl_is_terrain({'ProcessorVersion': '9'})
    assert not xmp_agl_is_terrain({'RelativeAltitude': '60'})
    assert not xmp_agl_is_terrain(None)


def test_frame_geometry_flags_terrain_agl_unless_overridden(tmp_path):
    path, _h, _t = _stamped_waldo(tmp_path)
    svc = ImageService(path, defer_load=True)
    svc.get_camera_intrinsics = lambda: dict(INTRINSICS)
    assert svc.get_frame_geometry().agl_terrain_referenced is True
    assert svc.get_frame_geometry(custom_altitude_ft=500.0).agl_terrain_referenced is False


def test_terrain_frames_are_not_anchor_evidence():
    """A WALDO pass 8 m above a ridge reads like a near-ground launch frame."""
    low_pass = SimpleNamespace(lat=LAT, lon=LON, agl_m=8.0, asl_alt_m=2000.0,
                               agl_terrain_referenced=True)
    service = AltitudeAnchorService(terrain_service=None,
                                    frame_geometry_fn=lambda image: low_pass)
    anchor = service.resolve([{'path': 'a.jpg'}, {'path': 'b.jpg'}])
    assert not anchor.resolved
    assert anchor.reason == REASON_INSUFFICIENT


def test_terrain_images_belong_to_no_segment():
    t0 = datetime(2026, 7, 23, 10, 0, 0)
    table = {
        'dji_a.jpg': ('SN1', t0, False),
        'waldo.jpg': ('SN1', t0 + timedelta(seconds=5), True),
        'dji_b.jpg': ('SN1', t0 + timedelta(seconds=10)),   # legacy 2-tuple reader
    }
    segments = AltitudeAnchorService.segment_mission(
        [{'path': p} for p in table], metadata_fn=lambda im: table[im['path']])
    assert [[im['path'] for im in seg] for seg in segments] == [['dji_a.jpg', 'dji_b.jpg']]


def test_segment_metadata_reads_the_terrain_flag(tmp_path):
    waldo, _h, _t = _stamped_waldo(tmp_path)
    plain = make_jpeg(tmp_path / "DJI_0001.JPG", LAT, LON, 400.0, make=b"DJI")
    assert AltitudeAnchorService._segment_metadata({'path': waldo})[2] is True
    assert AltitudeAnchorService._segment_metadata({'path': plain})[2] is False


def test_registry_never_anchors_a_waldo_image(tmp_path, monkeypatch):
    """End to end: a WALDO flight with a low pass near launch-like height
    gets no anchor; every consumer falls back to the terrain AGL chains."""
    paths = []
    for j, agl in enumerate([8.0, 600.0, 610.0, 620.0]):
        p, _h, _t = _stamped_waldo(tmp_path, name=f"0_000_00_{j:03d}.jpg", true_agl=agl,
                                   lat=LAT + j * 0.001,
                                   when=f"2026:07:23 10:00:{j * 4:02d}")
        paths.append(p)
    monkeypatch.setattr(AltitudeAnchorService, 'terrain',
                        property(lambda self: FlatTerrain(DEM, N)))
    set_mission_images([{'path': p} for p in paths])
    for p in paths:
        assert mission_anchor_elevation(offline_only=False, image_path=p) is None


def test_pod_honours_a_terrain_agl_against_the_ground_below():
    pod = CoveragePodService.__new__(CoveragePodService)
    cam_z, source = pod._resolve_cam_elev(
        nadir_elev=1200.0, reported_agl=500.0, agl_is_override=False,
        anchor=900.0, agl_is_terrain=True)
    assert (cam_z, source) == (1700.0, 'agl_terrain')
    # Unchanged for an ATO frame:
    cam_z, source = pod._resolve_cam_elev(1200.0, 500.0, False, 900.0)
    assert (cam_z, source) == (1400.0, 'anchor')
