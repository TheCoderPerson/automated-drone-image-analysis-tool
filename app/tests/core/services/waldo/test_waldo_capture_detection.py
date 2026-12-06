"""WALDO capture detection: the 0_/1_ filename prefix is not enough.

Regression for renamed drone imagery (e.g. ``1_DJI_0001.JPG``) being treated
as WALDO and having its real gimbal/altitude XMP overwritten.
"""

import importlib

import piexif
import pytest

from core.services.waldo import WaldoMetadataService
from helpers.MetaDataHelper import MetaDataHelper
from tests.core.services.waldo.waldo_fixtures import (
    DRONE_DJI_NS, FlatTerrain, make_jpeg, make_track,
)


def _exif(make=b"Canon", model=b"Canon EOS 5DS R"):
    zeroth = {}
    if make is not None:
        zeroth[piexif.ImageIFD.Make] = make
    if model is not None:
        zeroth[piexif.ImageIFD.Model] = model
    return {'0th': zeroth, 'Exif': {}, 'GPS': {}}


@pytest.mark.parametrize("exif, expected", [
    (_exif(), True),
    (_exif(make=b"Canon\x00"), True),
    (_exif(make=b"CANON", model=b"Canon EOS 5DS"), True),
    (_exif(make=b"DJI", model=b"FC6310"), False),
    (_exif(make=b"Hasselblad", model=b"L2D-20c"), False),
    (_exif(make=None, model=None), False),
    (None, False),
])
def test_is_waldo_camera(exif, expected):
    assert WaldoMetadataService.is_waldo_camera(exif) is expected


def test_is_waldo_capture_needs_prefix_and_camera():
    assert WaldoMetadataService.is_waldo_capture("/x/0_000_01_001.jpg", exif=_exif()) == 0
    assert WaldoMetadataService.is_waldo_capture("/x/1_000_01_001.jpg", exif=_exif()) == 1
    assert WaldoMetadataService.is_waldo_capture(
        "/x/1_DJI_0001.JPG", exif=_exif(make=b"DJI", model=b"FC6310")) is None
    assert WaldoMetadataService.is_waldo_capture("/x/DJI_0001.JPG", exif=_exif()) is None


def test_is_waldo_capture_reads_exif_from_disk(tmp_path):
    canon = make_jpeg(tmp_path / "0_000_01_001.jpg", 39.0, -120.0, 1500.0)
    dji = make_jpeg(tmp_path / "1_DJI_0001.JPG", 39.0, -120.0, 1500.0, make=b"DJI")
    missing = str(tmp_path / "0_missing.jpg")
    assert WaldoMetadataService.is_waldo_capture(canon) == 0
    assert WaldoMetadataService.is_waldo_capture(dji) is None
    assert WaldoMetadataService.is_waldo_capture(missing) is None
    assert WaldoMetadataService.waldo_capture_paths([dji, canon, missing]) == [canon]


def test_foreign_drone_xmp_only_counts_without_waldo_marker():
    assert WaldoMetadataService.has_foreign_drone_xmp({'GimbalPitchDegree': '-90'})
    assert WaldoMetadataService.has_foreign_drone_xmp({'drone-dji:RelativeAltitude': '60'})
    assert not WaldoMetadataService.has_foreign_drone_xmp(
        {'GimbalPitchDegree': '-90', 'Processed': 'true', 'ProcessorVersion': '3'})
    assert not WaldoMetadataService.has_foreign_drone_xmp({'CaptureUtcCorrected': 'x'})
    assert not WaldoMetadataService.has_foreign_drone_xmp(None)


def _dji_renamed(tmp_path, n=4):
    paths = []
    for j in range(n):
        p = make_jpeg(tmp_path / f"1_DJI_{j:04d}.JPG", 39.0 + j * 0.0005, -120.0, 1100.0,
                      when=f"2026:07:23 10:00:{j * 3:02d}", make=b"DJI", model=b"FC6310")
        MetaDataHelper.add_xmp_fields(p, [
            (DRONE_DJI_NS, "GimbalPitchDegree", "-90.00"),
            (DRONE_DJI_NS, "GimbalYawDegree", "+45.00"),
            (DRONE_DJI_NS, "GimbalRollDegree", "+0.00"),
            (DRONE_DJI_NS, "RelativeAltitude", "+60.00")])
        paths.append(p)
    return paths


def _snapshot(paths):
    return {p: open(p, 'rb').read() for p in paths}


def test_prepass_leaves_renamed_drone_images_untouched(tmp_path):
    paths = _dji_renamed(tmp_path)
    before = _snapshot(paths)

    result = WaldoMetadataService(terrain_service=FlatTerrain()).process_folder(paths)

    assert result.processed == 0
    assert result.skipped == len(paths)
    assert _snapshot(paths) == before
    assert any("not taken by a WALDO camera" in n and "DJI FC6310" in n
               for n in result.notes)


def test_prepass_refuses_canon_files_carrying_aircraft_xmp(tmp_path):
    """Belt and braces: drone-dji attitude without the waldo marker means an
    aircraft wrote it - the pre-pass must not replace it, whatever the camera."""
    paths = make_track(tmp_path, n=3)
    MetaDataHelper.add_xmp_fields(paths[1], [
        (DRONE_DJI_NS, "GimbalPitchDegree", "-45.00"),
        (DRONE_DJI_NS, "RelativeAltitude", "+60.00")])
    before = open(paths[1], 'rb').read()

    result = WaldoMetadataService(terrain_service=FlatTerrain()).process_folder(paths)

    assert open(paths[1], 'rb').read() == before
    assert result.processed == 2
    assert result.skipped == 1


def test_prepass_still_processes_real_waldo_track(tmp_path):
    paths = make_track(tmp_path, n=4)
    result = WaldoMetadataService(terrain_service=FlatTerrain()).process_folder(paths)
    assert result.processed == 4, result.errors
    assert all(WaldoMetadataService.is_already_processed(p) for p in paths)


def test_clock_correction_skips_renamed_drone_images(tmp_path):
    paths = _dji_renamed(tmp_path, n=2)
    before = _snapshot(paths)
    result = WaldoMetadataService().apply_clock_correction(paths, -12, fixed_offset_h=-7.0)
    assert result.processed == 0 and result.skipped == 2
    assert _snapshot(paths) == before


def test_flight_log_records_exclude_renamed_drone_images(tmp_path):
    dji = _dji_renamed(tmp_path, n=2)
    waldo = make_track(tmp_path, n=2, prefix="0_000_02_")
    records, cancelled = WaldoMetadataService().collect_flight_log_records(dji + waldo)
    assert not cancelled
    assert sorted(r.path for r in records) == sorted(waldo)


def test_controller_ignores_renamed_drone_folder(tmp_path):
    controller_module = importlib.import_module(
        "core.controllers.images.viewer.WaldoPrePassController")
    dji = _dji_renamed(tmp_path, n=2)
    images = [{'path': p} for p in dji]
    assert controller_module.WaldoPrePassController.is_waldo_folder(images) is False

    waldo = make_track(tmp_path, n=1, prefix="0_000_03_")
    images.append({'path': waldo[0]})
    assert controller_module.WaldoPrePassController.is_waldo_folder(images) is True
