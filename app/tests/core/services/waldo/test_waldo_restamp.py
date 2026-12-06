"""#10: a WALDO stamp is current only while the inputs it was made from are.

Regressions: only the processor version was compared, so choosing another
DEM provider or finding the trigger log after the first open never
refreshed a stamp; and a partial pass (images added later, a cancelled run)
derived headings and orientation from the unstamped subset alone, so those
images could disagree with the rest of their camera.
"""

import pytest

from core.services.waldo import WaldoMetadataService
from core.services.waldo.WaldoMetadataService import (
    ATTITUDE_SOURCE_TRACKLOG,
    ATTITUDE_SOURCE_XMP,
    FLIGHTLOG_SIGNATURE_XMP,
    LEVEL_YAW_XMP,
    SYNTHESIS_INPUTS_XMP,
    WALDO_NAMESPACE_URI,
)
from helpers.MetaDataHelper import MetaDataHelper
from tests.core.services.waldo.waldo_fixtures import DRONE_DJI_NS, FlatTerrain, make_jpeg, make_track


class _Terrain(FlatTerrain):
    def __init__(self, provider_id="flat-test", **kw):
        super().__init__(**kw)
        self.provider_id = provider_id


def _xmp(path):
    return MetaDataHelper.get_xmp_data_merged(path) or {}


def _inputs(path):
    return WaldoMetadataService._parse_inputs(
        WaldoMetadataService._xmp_get(_xmp(path), SYNTHESIS_INPUTS_XMP, 'waldo'))


def _run(paths, provider_id="flat-test", **kw):
    return WaldoMetadataService(terrain_service=_Terrain(provider_id), **kw).process_folder(paths)


def _kml(path, names_positions):
    marks = "".join(
        f'<Placemark> <name>{n} </name> <Point> <coordinates>{lon:.6f},{lat:.6f},2400.00'
        f'</coordinates> </Point> </Placemark>\n' for n, lat, lon in names_positions)
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n'
                    f'<Document> <name>T</name>\n{marks}</Document>\n</kml>\n', encoding="utf-8")
    return str(path)


def test_stamp_records_its_inputs_and_is_then_current(tmp_path):
    paths = make_track(tmp_path)
    first = _run(paths)
    assert first.processed == len(paths)
    assert _inputs(paths[0]) == {'dem': 'flat-test', 'kml': 'none', 'orient': 'model'}

    again = _run(paths)
    assert (again.processed, again.already_current) == (0, len(paths))
    assert not WaldoMetadataService(dem_id="flat-test").synthesis_pending(paths)


def test_another_dem_provider_restamps(tmp_path):
    paths = make_track(tmp_path)
    _run(paths, provider_id="terrarium")
    assert WaldoMetadataService(dem_id="usgs_3dep_local").synthesis_pending(paths)

    result = _run(paths, provider_id="usgs_3dep_local")
    assert result.processed == len(paths)
    assert _inputs(paths[-1])['dem'] == "usgs_3dep_local"


def test_trigger_log_found_after_the_first_open_restamps_covered_images(tmp_path):
    paths = make_track(tmp_path, n=6, prefix="0_000_01_")
    _run(paths)
    assert _inputs(paths[0])['kml'] == 'none'

    # The log arrives later; it says the run was flown SOUTHBOUND (trigger
    # order reversed), which timestamp ordering could not know.
    positions = [(f"000_01_{j:03d}", 39.0 + j * 0.0005, -120.0) for j in range(6)]
    _kml(tmp_path / "20260723_1_Triggers.kml", positions)
    assert WaldoMetadataService(dem_id="flat-test").synthesis_pending(paths)

    result = _run(paths)
    assert result.processed == len(paths)
    assert _inputs(paths[0])['kml'] not in ('none', '', None)
    assert not WaldoMetadataService(dem_id="flat-test").synthesis_pending(paths)


def test_images_added_later_get_headings_from_the_whole_flight(tmp_path):
    """Alone, one new image has no neighbour to derive a heading from: the
    old subset-only pass reported "Heading unavailable" for it."""
    paths = make_track(tmp_path, n=6)
    _run(paths[:5])
    result = _run(paths)
    assert result.errors == []
    assert (result.processed, result.already_current) == (1, 5)
    flight_yaw = float(WaldoMetadataService._xmp_get(_xmp(paths[5]), 'FlightYawDegree', 'drone-dji'))
    assert flight_yaw == pytest.approx(0.0, abs=1.0) or flight_yaw == pytest.approx(360.0, abs=1.0)


def test_orientation_decision_change_restamps_the_whole_camera(tmp_path, monkeypatch):
    cam0 = make_track(tmp_path, n=5, prefix="0_000_01_")
    cam1 = make_track(tmp_path, n=5, prefix="1_000_01_")
    _run(cam0[:4] + cam1)

    # A new cam-0 image arrives, and with it enough frames for the
    # measurement to confidently overrule the mounting model.
    monkeypatch.setattr(WaldoMetadataService, 'measure_image_up_orientation',
                        lambda self, records, cam_idx, cancel_cb=None:
                        ('offset', 0.0) if cam_idx == 0 else None)
    result = _run(cam0 + cam1)
    # Every cam-0 image now follows the one decision; cam 1 is untouched.
    assert (result.processed, result.already_current) == (5, 5)
    assert {_inputs(p)['orient'] for p in cam0} == {'offset:+0'}
    assert {_inputs(p)['orient'] for p in cam1} == {'model'}


def test_restamp_clears_the_flight_log_composition(tmp_path):
    paths = make_track(tmp_path)
    _run(paths, provider_id="a")
    MetaDataHelper.add_xmp_fields(paths[0], [
        (WALDO_NAMESPACE_URI, FLIGHTLOG_SIGNATURE_XMP, "v1|p10|abc|clk:none/none"),
        (WALDO_NAMESPACE_URI, LEVEL_YAW_XMP, "+180.0000"),
        (WALDO_NAMESPACE_URI, ATTITUDE_SOURCE_XMP, ATTITUDE_SOURCE_TRACKLOG),
        (DRONE_DJI_NS, "FlightPitchDegree", "+2.0000"),
        (DRONE_DJI_NS, "FlightRollDegree", "+6.0000"),
    ])
    result = _run(paths, provider_id="b")
    xmp = _xmp(paths[0])
    for tag in (FLIGHTLOG_SIGNATURE_XMP, LEVEL_YAW_XMP, ATTITUDE_SOURCE_XMP):
        assert WaldoMetadataService._xmp_get(xmp, tag, 'waldo') is None
    for tag in ("FlightPitchDegree", "FlightRollDegree"):
        assert WaldoMetadataService._xmp_get(xmp, tag, 'drone-dji') is None
    assert any("flight-log attitude" in note for note in result.notes)


def test_unstamped_stray_image_alone_is_pending(tmp_path):
    path = make_jpeg(tmp_path / "0_000_00_001.jpg", 39.0, -120.0, 2000.0)
    assert WaldoMetadataService(dem_id="flat-test").synthesis_pending([path])
    assert not WaldoMetadataService(dem_id="flat-test").synthesis_pending([])
