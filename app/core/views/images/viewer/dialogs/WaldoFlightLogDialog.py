"""
WaldoFlightLogDialog - Calibrate and apply a ForeFlight track log's attitude.

Two-phase modal mirroring WaldoClockCorrectionDialog:

1. Calibration (worker thread): reads per-image metadata, then fits each
   candidate CSV's clock offset against the image GPS positions and the
   attitude channel's lag against coordinated-turn physics. The first
   candidate whose fit is accepted wins; a bad fit means "wrong log for
   this folder" and is skipped.
2. Confirmation + apply (worker thread): shows the fit statistics for the
   operator to sanity-check, then stamps per-image camera attitude and the
   refined capture time. In auto mode (remembered acceptance) the
   confirmation page is skipped and a silent re-apply runs with progress.

"Not Now" only dismisses the offer until ADIAT restarts; it is never stored.
Only "Don't Ask Again" records a standing refusal, and Preferences can
forget either kind of remembered choice.
"""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QWidget

from core.views.images.viewer.dialogs.WaldoWorkerDialog import WaldoWorkerDialog
from core.views.images.viewer.ui.WaldoFlightLogDialog_ui import Ui_WaldoFlightLogDialog

from core.services.waldo import WaldoMetadataService, WaldoProcessResult
from core.services.waldo.WaldoFlightLog import (
    FlightLogFit,
    FlightLogTrack,
    WaldoFlightLogService,
)


class _CalibrateWorker(QThread):
    progress = Signal(int, int, str)
    finished_with_result = Signal(object)  # (fit|None, track|None, records, fail_reason)

    def __init__(self, metadata_service: WaldoMetadataService,
                 flight_service: WaldoFlightLogService,
                 image_paths: List[str], candidate_logs: List[str]):
        super().__init__()
        self._metadata_service = metadata_service
        self._flight_service = flight_service
        self._image_paths = image_paths
        self._candidate_logs = candidate_logs
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            records, cancelled = self._metadata_service.collect_flight_log_records(
                self._image_paths,
                progress_cb=lambda i, n, name: self.progress.emit(i, n, name),
                cancel_cb=lambda: self._cancelled,
            )
            if cancelled:
                self.finished_with_result.emit((None, None, [], "cancelled"))
                return
            usable = [r for r in records
                      if r.error is None and r.capture_epoch is not None and r.lat is not None]
            images = [(r.capture_epoch, r.lat, r.lon) for r in usable]
            # Each WALDO camera body keeps its own clock: fit them apart.
            cameras = [r.cam_idx for r in usable]
            if not images:
                self.finished_with_result.emit(
                    (None, None, records, self.tr("No images with resolvable GPS + capture time.")))
                return
            reason = self.tr("No ForeFlight track log found for this folder.")
            for log_path in self._candidate_logs:
                if self._cancelled:
                    self.finished_with_result.emit((None, None, records, "cancelled"))
                    return
                self.progress.emit(0, 0, self.tr("Calibrating {name}...").format(
                    name=log_path.rsplit('\\', 1)[-1].rsplit('/', 1)[-1]))
                fit = self._flight_service.calibrate(log_path, images, cameras=cameras)
                if fit.accepted:
                    track = self._flight_service.parse(log_path)
                    self.finished_with_result.emit((fit, track, records, None))
                    return
                reason = fit.reason
            self.finished_with_result.emit((None, None, records, reason))
        except Exception as e:
            self.finished_with_result.emit((None, None, [], f"{e!r}"))


class _ApplyWorker(QThread):
    progress = Signal(int, int, str)
    finished_with_result = Signal(object)

    def __init__(self, metadata_service: WaldoMetadataService, records,
                 fit: FlightLogFit, track: FlightLogTrack):
        super().__init__()
        self._metadata_service = metadata_service
        self._records = records
        self._fit = fit
        self._track = track
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            result = self._metadata_service.apply_flight_log_attitude(
                self._records, self._fit, self._track,
                progress_cb=lambda i, n, name: self.progress.emit(i, n, name),
                cancel_cb=lambda: self._cancelled,
            )
        except Exception as e:
            result = WaldoProcessResult()
            result.errors.append(("<service>", f"{e!r}"))
        self.finished_with_result.emit(result)


class WaldoFlightLogDialog(WaldoWorkerDialog, Ui_WaldoFlightLogDialog):
    """Calibration + confirmation + progress dialog for the flight-log stage."""

    def __init__(self, parent, metadata_service: WaldoMetadataService,
                 flight_service: WaldoFlightLogService,
                 image_paths: List[str], candidate_logs: List[str],
                 auto_apply: bool = False):
        if parent is not None and not isinstance(parent, QWidget):
            parent = None
        super().__init__(parent)
        self.setupUi(self)  # resources/views/images/viewer/WaldoFlightLogDialog.ui
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._metadata_service = metadata_service
        self._flight_service = flight_service
        self._image_paths = image_paths
        self._candidate_logs = candidate_logs
        self._auto_apply = auto_apply
        self._records = []
        self._track: Optional[FlightLogTrack] = None
        self._result: WaldoProcessResult = WaldoProcessResult()

        # Outcome flags the caller reads after exec():
        self.applied = False
        self.declined = False         # Not Now or Don't Ask Again
        self.never_ask = False        # Don't Ask Again: store a standing refusal
        self.remember_choice = False  # Apply: re-apply on later opens
        self.fit: Optional[FlightLogFit] = None

        for hidden in (self.statsLabel, self.rememberCheck, self.summaryText,
                       self.applyButton, self.declineButton, self.neverButton, self.okButton):
            hidden.setVisible(False)
        self.applyButton.clicked.connect(self._on_apply)
        self.declineButton.clicked.connect(self._on_decline)
        self.neverButton.clicked.connect(self._on_never_ask)
        self.cancelButton.clicked.connect(self._on_cancel)
        self.okButton.clicked.connect(self.accept)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        if self._worker is None:
            self._start_calibration()

    @property
    def result_data(self) -> WaldoProcessResult:
        return self._result

    # ------------------------------------------------------------------
    # Calibration phase
    # ------------------------------------------------------------------

    def _start_calibration(self):
        worker = _CalibrateWorker(
            self._metadata_service, self._flight_service,
            self._image_paths, self._candidate_logs)
        worker.progress.connect(self._on_progress)
        worker.finished_with_result.connect(self._on_calibrated)
        self._launch_worker(worker)

    def _on_calibrated(self, payload: Tuple):
        fit, track, records, fail_reason = payload
        self._records = records
        self._track = track
        self.fit = fit

        if fit is None:
            if fail_reason == "cancelled" or self._auto_apply:
                # Silent for auto mode: a remembered log that stops fitting
                # (file moved, folder re-tasked) must not nag on every open.
                self.reject()
                return
            self.progressBar.setVisible(False)
            self.statusLabel.setText(self.tr(
                "The track log does not match these images: {reason}").format(
                    reason=fail_reason))
            self.cancelButton.setVisible(False)
            self.okButton.setVisible(True)
            return

        if self._auto_apply:
            self._start_apply()
            return

        lines = [self.tr("Track log: {name}").format(name=fit.log_path)]
        lines.extend(self._clock_lines(fit))
        lines += [
            self.tr("Images sit {d:.0f} m from the flight track on average "
                    "({p:.0%} matched)").format(d=fit.mean_track_dist_m,
                                                p=fit.matched_fraction),
        ]
        if fit.attitude_reliable:
            lines.append(self.tr(
                "Attitude channel verified against turn physics "
                "(correlation {c:.2f}, recorded {lag:+.0f} s late)").format(
                    c=fit.lag_correlation, lag=fit.attitude_lag_s))
            lines.append(self.tr(
                "Bank during capture: {lo:+.1f}° to {hi:+.1f}°").format(
                    lo=fit.bank_min_deg, hi=fit.bank_max_deg))
        else:
            lines.append(self.tr(
                "Attitude channel is NOT reliable (correlation {c:.2f}) - "
                "only the capture-time refinement will be stamped").format(
                    c=fit.lag_correlation))
        self.statsLabel.setText("\n".join(f"• {line}" for line in lines))
        self.statsLabel.setVisible(True)
        self.rememberCheck.setVisible(True)
        self.progressBar.setVisible(False)
        self.statusLabel.setVisible(False)
        self.applyButton.setVisible(True)
        self.applyButton.setDefault(True)
        self.declineButton.setVisible(True)
        self.neverButton.setVisible(True)
        self.cancelButton.setVisible(False)

    def _clock_lines(self, fit: FlightLogFit) -> List[str]:
        """One clock line for the folder, or one per camera body when the
        fit separated them (each WALDO camera keeps its own clock)."""
        def direction(offset):
            return self.tr("ahead of") if offset < 0 else self.tr("behind")

        if len(fit.camera_offsets_s) < 2:
            offset = fit.clock_offset_s
            return [self.tr("Camera clock is {n:.1f} s {direction} GPS time").format(
                n=abs(offset), direction=direction(offset))]
        lines = []
        for cam_idx in sorted(fit.camera_offsets_s, key=str):
            offset = fit.camera_offsets_s[cam_idx]
            camera = WaldoMetadataService.camera_label(cam_idx)
            if offset is None:
                lines.append(self.tr(
                    "Images from {camera} do not lie on this track (mean distance "
                    "{d:.0f} m): their capture time and attitude stay unrefined. "
                    "Check that camera's clock.").format(
                        camera=camera, d=fit.camera_track_dist_m.get(cam_idx, float('nan'))))
            else:
                lines.append(self.tr("Clock of {camera} is {n:.1f} s {direction} GPS time").format(
                    camera=camera, n=abs(offset), direction=direction(offset)))
        return lines

    # ------------------------------------------------------------------
    # Apply phase
    # ------------------------------------------------------------------

    def _on_apply(self):
        self.remember_choice = self.rememberCheck.isChecked()
        self._start_apply()

    def _start_apply(self):
        for w in (self.introLabel, self.statsLabel, self.rememberCheck,
                  self.applyButton, self.declineButton, self.neverButton):
            w.setVisible(False)
        self.progressBar.setRange(0, max(1, len(self._records)))
        self.progressBar.setValue(0)
        self.progressBar.setVisible(True)
        self.statusLabel.setText(self.tr("Stamping flight-log attitude..."))
        self.statusLabel.setVisible(True)
        self.cancelButton.setVisible(True)

        worker = _ApplyWorker(
            self._metadata_service, self._records, self.fit, self._track)
        worker.progress.connect(self._on_progress)
        worker.finished_with_result.connect(self._on_finished)
        self._launch_worker(worker)

    def _on_decline(self):
        """Not Now: dismiss for this session only (never stored)."""
        self.declined = True
        self.reject()

    def _on_never_ask(self):
        self.declined = True
        self.never_ask = True
        self.reject()

    def _on_cancel(self):
        self._request_cancel()

    def _request_cancel(self):
        super()._request_cancel()
        self.cancelButton.setEnabled(False)
        self.cancelButton.setText(self.tr("Cancelling..."))

    def _on_progress(self, current: int, total: int, status_text: str):
        if total > 0:
            if self.progressBar.maximum() != total:
                self.progressBar.setRange(0, total)
            self.progressBar.setValue(current)
        elif self.progressBar.maximum() != 0:
            self.progressBar.setRange(0, 0)
        self.statusLabel.setText(status_text)

    def _on_finished(self, result: WaldoProcessResult):
        self._result = result
        self.applied = not result.cancelled
        if self._auto_apply:
            # Silent re-apply: no summary page, just finish.
            self.accept()
            return
        self.statusLabel.setVisible(False)
        self.progressBar.setRange(0, max(1, self.progressBar.value() or 1))
        self.progressBar.setValue(self.progressBar.maximum())

        lines = []
        lines.append(self.tr("Stamped:          {n}").format(n=result.processed))
        lines.append(self.tr("Already current:  {n}").format(n=result.already_current))
        lines.append(self.tr("Errors:           {n}").format(n=len(result.errors)))
        for note in result.notes:
            lines.append("")
            lines.append(note)
        if result.cancelled:
            lines.append("")
            lines.append(self.tr("Cancelled - remaining images are unstamped."))
        for name, msg in result.errors[:20]:
            lines.append(f"  {name}: {msg}")
        self.summaryText.setPlainText("\n".join(lines))
        self.summaryText.setVisible(True)
        self.cancelButton.setVisible(False)
        self.okButton.setVisible(True)
        self.okButton.setDefault(True)
        self.okButton.setFocus()
