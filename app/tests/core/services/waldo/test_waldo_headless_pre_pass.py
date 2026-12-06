"""#15: a command-line batch stamps WALDO captures before analysing them.

Regression: the pre-pass ran only when the viewer opened results, so an
algorithm that sizes objects from GSD found no altitude on a WALDO folder's
first analysis. Headless, the synthesis runs alone; a camera whose clock
fault proof would be destroyed by stamping is held back for the operator.
"""

import json

from core.services.waldo import ClockCorrectionProposal, WaldoClockDecisions, WaldoMetadataService
from core.services.waldo.WaldoHeadlessPrePass import run_headless_pre_pass
from helpers.MetaDataHelper import MetaDataHelper
from tests.core.services.waldo.waldo_fixtures import FlatTerrain, make_track


class _Settings:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def get_setting(self, name, default_value=None):
        return self.values.get(name, default_value)

    def set_setting(self, name, value):
        self.values[name] = value


def _stamped(path):
    xmp = MetaDataHelper.get_xmp_data_merged(path) or {}
    return WaldoMetadataService._xmp_get(xmp, 'RelativeAltitude', 'drone-dji') is not None


def _run(tmp_path, settings=None, **kw):
    lines = []
    result = run_headless_pre_pass(str(tmp_path), settings_service=settings or _Settings(),
                                   message_cb=lines.append, terrain_factory=FlatTerrain, **kw)
    return result, lines


def _proposal(face_shift_h):
    return ClockCorrectionProposal(
        face_shift_h=face_shift_h, tz_name="America/Los_Angeles", fixed_offset_h=-8,
        evidence=["e"], sample_name="0_a.jpg", sample_face="x", sample_corrected_utc="y")


def test_no_waldo_capture_is_a_no_op(tmp_path):
    (tmp_path / "DJI_0001.JPG").write_bytes(b"x")
    result, lines = _run(tmp_path)
    assert result is None and lines == []


def test_captures_in_sortie_subfolders_are_stamped_once(tmp_path):
    cam0 = make_track(tmp_path, n=5, subdir="sortie1")
    cam1 = make_track(tmp_path, n=5, prefix="1_000_01_", subdir="sortie1")
    result, lines = _run(tmp_path)
    assert result.processed == 10 and result.errors == []
    assert all(_stamped(p) for p in cam0 + cam1)
    assert any("10 image(s) stamped" in line for line in lines)

    again, _ = _run(tmp_path)
    assert (again.processed, again.already_current) == (0, 10)


def test_output_folder_inside_the_input_is_skipped(tmp_path):
    inside = make_track(tmp_path, n=4, subdir="out")
    make_track(tmp_path, n=4, subdir="in")
    result, _ = _run(tmp_path, exclude_roots=(str(tmp_path / "out"),))
    assert result.processed == 4
    assert not any(_stamped(p) for p in inside)


def test_unanswered_clock_proof_holds_its_camera_back(tmp_path, monkeypatch):
    cam0 = make_track(tmp_path, n=5)
    cam1 = make_track(tmp_path, n=5, prefix="1_000_01_")
    monkeypatch.setattr(
        WaldoMetadataService, 'propose_clock_correction',
        lambda self, paths: _proposal(-12) if WaldoMetadataService.is_waldo_image(paths[0]) == 0 else None)
    result, lines = _run(tmp_path)
    assert result.processed == 5
    assert not any(_stamped(p) for p in cam0)
    assert all(_stamped(p) for p in cam1)
    assert len(result.warnings) >= 1 and "camera 0" in result.warnings[0]
    assert any("open them in ADIAT" in line for line in lines)


def test_answered_or_mtime_free_proof_does_not_hold_back(tmp_path, monkeypatch):
    cam0 = make_track(tmp_path, n=5)
    # A remembered choice answers the ahead-of-file-time proof...
    settings = _Settings()
    WaldoClockDecisions.store_for(cam0, {'decision': 'declined'}, 0, settings)
    monkeypatch.setattr(WaldoMetadataService, 'propose_clock_correction',
                        lambda self, paths: _proposal(-12))
    result, _ = _run(tmp_path, settings=settings)
    assert result.processed == 5
    assert json.loads(settings.values[WaldoClockDecisions.CLOCK_DECISIONS_SETTING])


def test_timezone_only_proof_survives_stamping_so_is_not_held_back(tmp_path, monkeypatch):
    make_track(tmp_path, n=5)
    monkeypatch.setattr(WaldoMetadataService, 'propose_clock_correction',
                        lambda self, paths: _proposal(0))
    result, _ = _run(tmp_path)
    assert result.processed == 5 and result.warnings == []
