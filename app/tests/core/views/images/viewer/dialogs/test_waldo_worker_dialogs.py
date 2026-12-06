"""Closing a WALDO dialog must stop its worker before the dialog goes away.

Regression: Esc closed the pre-pass dialog at once while its worker kept
rewriting images; the controller read an empty, NOT-cancelled result and
started the clock / flight-log stages on the same files. The window close
button waited a fixed 2 s and then abandoned the thread too.
"""

import threading
import time

from PySide6.QtCore import Qt

from core.services.waldo import ClockCorrectionProposal, WaldoProcessResult
from core.services.waldo.WaldoFlightLog import WaldoFlightLogService
from core.views.images.viewer.dialogs.WaldoClockCorrectionDialog import (
    WaldoClockCorrectionDialog,
)
from core.views.images.viewer.dialogs.WaldoFlightLogDialog import WaldoFlightLogDialog
from core.views.images.viewer.dialogs.WaldoPrePassDialog import WaldoPrePassDialog

PATHS = ["/x/0_000_00_001.jpg", "/x/0_000_00_002.jpg"]


class _CancellableService:
    """Runs until told to cancel (or a safety deadline), like the real loops."""

    def __init__(self):
        self.started = threading.Event()
        self.saw_cancel = False

    def _run(self, cancel_cb):
        self.started.set()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if cancel_cb and cancel_cb():
                self.saw_cancel = True
                break
            time.sleep(0.005)
        result = WaldoProcessResult()
        result.cancelled = self.saw_cancel
        return result

    def process_folder(self, paths, progress_cb=None, cancel_cb=None):
        return self._run(cancel_cb)

    def apply_clock_correction(self, paths, face_shift_h, tz_name=None, fixed_offset_h=None,
                               progress_cb=None, cancel_cb=None):
        return self._run(cancel_cb)

    def collect_flight_log_records(self, paths, progress_cb=None, cancel_cb=None):
        self._run(cancel_cb)
        return [], True


def _proposal():
    return ClockCorrectionProposal(
        face_shift_h=-12, tz_name="America/Los_Angeles", fixed_offset_h=None,
        evidence=["e"], sample_name="0_a.jpg", sample_face="2026:07:23 18:49:37",
        sample_corrected_utc="2026-07-23 13:49:37 UTC")


def _assert_waits_then_closes(qtbot, dlg, svc, close_action):
    assert svc.started.wait(5)
    close_action(dlg)
    # Still open: the worker has been asked to stop, not abandoned.
    assert dlg.isVisible()
    qtbot.waitUntil(lambda: not dlg.isVisible(), timeout=5000)
    assert svc.saw_cancel
    assert not dlg.worker_running()


def test_prepass_escape_cancels_and_waits_for_the_worker(qtbot):
    svc = _CancellableService()
    dlg = WaldoPrePassDialog(None, svc, PATHS)
    qtbot.addWidget(dlg)
    dlg.show()
    _assert_waits_then_closes(qtbot, dlg, svc, lambda d: qtbot.keyClick(d, Qt.Key_Escape))
    # The caller now sees what really happened.
    assert dlg.result_data.cancelled is True


def test_prepass_window_close_cancels_and_waits_for_the_worker(qtbot):
    svc = _CancellableService()
    dlg = WaldoPrePassDialog(None, svc, PATHS)
    qtbot.addWidget(dlg)
    dlg.show()
    _assert_waits_then_closes(qtbot, dlg, svc, lambda d: d.close())
    assert dlg.result_data.cancelled is True


def test_prepass_cancel_button_shows_cancelling_and_keeps_summary(qtbot):
    svc = _CancellableService()
    dlg = WaldoPrePassDialog(None, svc, PATHS)
    qtbot.addWidget(dlg)
    dlg.show()
    assert svc.started.wait(5)
    qtbot.mouseClick(dlg.cancelButton, Qt.LeftButton)
    assert not dlg.cancelButton.isEnabled()
    qtbot.waitUntil(lambda: dlg.okButton.isVisible(), timeout=5000)
    assert dlg.isVisible()          # Cancel shows the summary; only OK closes
    assert dlg.result_data.cancelled is True
    qtbot.mouseClick(dlg.okButton, Qt.LeftButton)
    qtbot.waitUntil(lambda: not dlg.isVisible(), timeout=5000)


def test_clock_dialog_escape_during_apply_waits_for_the_worker(qtbot):
    svc = _CancellableService()
    dlg = WaldoClockCorrectionDialog(None, svc, PATHS, _proposal())
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.mouseClick(dlg.applyButton, Qt.LeftButton)
    _assert_waits_then_closes(qtbot, dlg, svc, lambda d: qtbot.keyClick(d, Qt.Key_Escape))
    assert dlg.applied is False


def test_flight_log_dialog_escape_during_calibration_waits(qtbot):
    svc = _CancellableService()
    dlg = WaldoFlightLogDialog(None, svc, WaldoFlightLogService(), PATHS, ["/x/log.csv"])
    qtbot.addWidget(dlg)
    dlg.show()
    _assert_waits_then_closes(qtbot, dlg, svc, lambda d: qtbot.keyClick(d, Qt.Key_Escape))
    assert dlg.applied is False


def test_escape_without_a_worker_closes_immediately(qtbot):
    dlg = WaldoClockCorrectionDialog(None, _CancellableService(), PATHS, _proposal())
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.keyClick(dlg, Qt.Key_Escape)
    assert not dlg.isVisible()


def test_flight_log_not_now_and_dont_ask_again(qtbot):
    """#6: "Not Now" is a dismissal; only "Don't Ask Again" is a refusal."""
    for button, never in (('declineButton', False), ('neverButton', True)):
        dlg = WaldoFlightLogDialog(None, _CancellableService(), WaldoFlightLogService(),
                                   PATHS, ["/x/log.csv"])
        qtbot.addWidget(dlg)
        getattr(dlg, button).click()
        assert dlg.declined is True
        assert dlg.never_ask is never
        assert dlg.remember_choice is False


def test_flight_log_confirmation_shows_each_cameras_clock(qtbot):
    """#14: the two camera bodies keep separate clocks; the operator sees both,
    and a camera that did not fit is called out rather than hidden."""
    from core.services.waldo.WaldoFlightLog import FlightLogFit
    dlg = WaldoFlightLogDialog(None, _CancellableService(), WaldoFlightLogService(),
                               PATHS, ["/x/log.csv"])
    qtbot.addWidget(dlg)
    single = dlg._clock_lines(FlightLogFit("log.csv", "ab", True, clock_offset_s=-17.0))
    assert single == ["Camera clock is 17.0 s ahead of GPS time"]

    fit = FlightLogFit("log.csv", "ab", True, clock_offset_s=-17.0,
                       camera_offsets_s={0: -17.0, 1: None},
                       camera_track_dist_m={0: 3.0, 1: 4200.0})
    lines = dlg._clock_lines(fit)
    assert len(lines) == 2
    assert "right pod" in lines[0] and "17.0 s ahead of" in lines[0]
    assert "left pod" in lines[1] and "4200 m" in lines[1] and "unrefined" in lines[1]


def test_dialogs_are_built_from_their_ui_files(qtbot):
    """CLAUDE.md 2.6: each WALDO dialog's layout comes from its .ui under
    resources/views/images/viewer/, through the generated Ui_ class."""
    from core.views.images.viewer.ui.WaldoClockCorrectionDialog_ui import Ui_WaldoClockCorrectionDialog
    from core.views.images.viewer.ui.WaldoFlightLogDialog_ui import Ui_WaldoFlightLogDialog
    from core.views.images.viewer.ui.WaldoPrePassDialog_ui import Ui_WaldoPrePassDialog

    dialogs = [
        (WaldoPrePassDialog(None, _CancellableService(), PATHS), Ui_WaldoPrePassDialog),
        (WaldoClockCorrectionDialog(None, _CancellableService(), PATHS, _proposal()),
         Ui_WaldoClockCorrectionDialog),
        (WaldoFlightLogDialog(None, _CancellableService(), WaldoFlightLogService(), PATHS,
                              ["/x/log.csv"]), Ui_WaldoFlightLogDialog),
    ]
    for dlg, ui_class in dialogs:
        qtbot.addWidget(dlg)
        assert isinstance(dlg, ui_class)
        assert dlg.objectName() == ui_class.__name__[len("Ui_"):]
