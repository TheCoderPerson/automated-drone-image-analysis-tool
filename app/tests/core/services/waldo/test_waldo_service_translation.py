"""Operator-facing WALDO service text goes through Qt's translator.

Regression: the warnings, notes and fit reasons the WALDO services hand to
the dialogs and the command line were plain f-strings, so they had no
catalog entry and shipped in English in every locale. The translator
installed here marks each string it is asked for, so a marked result proves
the string was looked up at runtime under the context lupdate files it in.
"""

import importlib

import pytest
from PySide6.QtCore import QCoreApplication, QTranslator

from core.services.waldo import ClockCorrectionProposal, WaldoMetadataService
from core.services.waldo.WaldoFlightLog import WaldoFlightLogService
from core.services.waldo.WaldoHeadlessPrePass import run_headless_pre_pass
from tests.core.services.waldo.test_waldo_flight_log import T0, _line_rows, _write_log
from tests.core.services.waldo.test_waldo_metadata_service import _audit_exif
from tests.core.services.waldo.waldo_fixtures import FlatTerrain, make_track

MARK = "»"
WALDO_CONTEXTS = ("WaldoMetadataService", "WaldoFlightLogService", "WaldoHeadlessPrePass")


class _MarkingTranslator(QTranslator):
    def __init__(self):
        super().__init__()
        self.looked_up = []

    def isEmpty(self):
        return False

    def translate(self, context, source_text, disambiguation=None, n=-1):
        if context in WALDO_CONTEXTS:
            self.looked_up.append(context)
            return MARK + source_text
        return source_text


@pytest.fixture
def marking_translator(qapp):
    translator = _MarkingTranslator()
    QCoreApplication.installTranslator(translator)
    yield translator
    QCoreApplication.removeTranslator(translator)


class _Settings:
    def get_setting(self, name, default_value=None):
        return default_value

    def set_setting(self, name, value):
        pass


def test_translator_is_consulted(marking_translator):
    assert QCoreApplication.translate("WaldoMetadataService", "probe") == MARK + "probe"


def test_flight_log_fit_reason_is_translated(tmp_path, marking_translator):
    log = _write_log(tmp_path / "log.csv", _line_rows(240))
    images = [(T0 + 60.0 + k, 36.5, -117.5) for k in range(0, 100, 10)]  # ~70 km off the track
    fit = WaldoFlightLogService().calibrate(log, images)
    assert fit.accepted is False
    assert fit.reason.startswith(MARK)
    assert "WaldoFlightLogService" in marking_translator.looked_up


def test_unreadable_flight_log_reason_is_translated(tmp_path, marking_translator):
    junk = tmp_path / "notes.csv"
    junk.write_text("not,a,track\n1,2,3\n", encoding="utf-8")
    fit = WaldoFlightLogService().calibrate(str(junk), [(T0, 37.0, -118.0)])
    assert fit.accepted is False
    assert fit.reason.startswith(MARK)


def test_capture_time_audit_warning_is_translated(tmp_path, monkeypatch, marking_translator):
    waldo_module = importlib.import_module('core.services.waldo.WaldoMetadataService')
    p = str(tmp_path / '0_000_00_000.jpg')
    open(p, 'wb').write(b'x')
    monkeypatch.setattr(waldo_module.MetaDataHelper, 'get_exif_data_piexif',
                        lambda path: _audit_exif(b'2026:07:25 09:00:00', b'-06:00'))
    monkeypatch.setattr(waldo_module.LocationInfo, 'get_gps',
                        lambda exif_data: {'latitude': 41.3, 'longitude': -122.9})

    warnings = WaldoMetadataService().audit_capture_times([p])
    assert warnings and all(w.startswith(MARK) for w in warnings)


def test_headless_pre_pass_messages_are_translated(tmp_path, monkeypatch, marking_translator):
    make_track(tmp_path, n=5)
    make_track(tmp_path, n=5, prefix="1_000_01_")
    proposal = ClockCorrectionProposal(
        face_shift_h=-12, tz_name="America/Los_Angeles", fixed_offset_h=-8,
        evidence=["e"], sample_name="0_a.jpg", sample_face="x", sample_corrected_utc="y")
    monkeypatch.setattr(
        WaldoMetadataService, 'propose_clock_correction',
        lambda self, paths: proposal if WaldoMetadataService.is_waldo_image(paths[0]) == 0 else None)

    lines = []
    result = run_headless_pre_pass(str(tmp_path), settings_service=_Settings(),
                                   message_cb=lines.append, terrain_factory=FlatTerrain)
    assert result.processed == 5
    assert result.warnings and result.warnings[0].startswith(MARK)  # camera 0 held back
    assert any(line.startswith(MARK + "Synthesizing") for line in lines)
    assert any(line.startswith(MARK + "WALDO metadata:") for line in lines)
    assert "WaldoHeadlessPrePass" in marking_translator.looked_up
