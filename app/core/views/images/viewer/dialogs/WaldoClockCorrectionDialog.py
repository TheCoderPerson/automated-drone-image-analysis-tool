"""
WaldoClockCorrectionDialog - Confirm and apply a camera clock correction.

Shown when the WALDO pre-pass detects the clock-fault signature (timezone
inconsistent with GPS longitude + capture time ~half a day ahead of the
file write time). Presents the evidence and the proposed correction with
editable values; on Apply, a worker thread stamps a corrected capture UTC
into the waldo XMP namespace of every image (non-destructive - the EXIF
fields are never modified). Sun/shadow features prefer the corrected time.

Can also run in auto mode (no confirmation page) to re-apply a previously
accepted correction to images that were added since.

"Not Now" only dismisses the offer until ADIAT restarts; it is never stored.
Only "Don't Ask Again" records a standing refusal, and Preferences can
forget either kind of remembered choice.
"""

from datetime import datetime
from typing import List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QWidget

from core.views.images.viewer.dialogs.WaldoWorkerDialog import WaldoWorkerDialog
from core.views.images.viewer.ui.WaldoClockCorrectionDialog_ui import Ui_WaldoClockCorrectionDialog

from core.services.waldo import (
    WaldoMetadataService,
    WaldoProcessResult,
    ClockCorrectionProposal,
)


class _ClockWorker(QThread):
    progress = Signal(int, int, str)
    finished_with_result = Signal(object)

    def __init__(self, service: WaldoMetadataService, image_paths: List[str],
                 face_shift_h: float, tz_name: Optional[str],
                 fixed_offset_h: Optional[float]):
        super().__init__()
        self._service = service
        self._image_paths = image_paths
        self._face_shift_h = face_shift_h
        self._tz_name = tz_name
        self._fixed_offset_h = fixed_offset_h
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            result = self._service.apply_clock_correction(
                self._image_paths,
                self._face_shift_h,
                tz_name=self._tz_name,
                fixed_offset_h=self._fixed_offset_h,
                progress_cb=lambda i, n, name: self.progress.emit(i, n, name),
                cancel_cb=lambda: self._cancelled,
            )
        except Exception as e:
            result = WaldoProcessResult()
            result.errors.append(("<service>", f"{e!r}"))
        self.finished_with_result.emit(result)


class WaldoClockCorrectionDialog(WaldoWorkerDialog, Ui_WaldoClockCorrectionDialog):
    """Confirmation + progress dialog for the WALDO clock correction."""

    def __init__(self, parent, service: WaldoMetadataService,
                 image_paths: List[str], proposal: ClockCorrectionProposal,
                 auto_apply: bool = False, camera_label: Optional[str] = None):
        if parent is not None and not isinstance(parent, QWidget):
            parent = None
        super().__init__(parent)
        self.setupUi(self)  # resources/views/images/viewer/WaldoClockCorrectionDialog.ui
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._service = service
        self._image_paths = image_paths
        self._proposal = proposal
        self._auto_apply = auto_apply
        self._result: WaldoProcessResult = WaldoProcessResult()

        # Outcome flags the controller reads after exec():
        self.applied = False          # worker ran to completion (not cancelled)
        self.declined = False         # Not Now or Don't Ask Again
        self.never_ask = False        # Don't Ask Again: store a standing refusal
        self.remember_choice = False  # Apply: re-apply to images added later
        self.accepted_face_shift_h: Optional[int] = None
        self.accepted_tz_text: Optional[str] = None

        if camera_label:
            self.introLabel.setText(self.tr(
                "The clock of {camera} appears to be misconfigured:").format(camera=camera_label))
            self.setWindowTitle(self.tr("WALDO Camera Clock Correction - {camera}").format(
                camera=camera_label))
        self.evidenceLabel.setText("\n".join(f"• {line}" for line in proposal.evidence))
        self.shiftSpin.setValue(proposal.face_shift_h)
        self.tzEdit.setText(proposal.tz_name or (
            f"{proposal.fixed_offset_h:+.1f}" if proposal.fixed_offset_h is not None else ""))

        for hidden in (self.progressBar, self.statusLabel, self.summaryText,
                       self.cancelButton, self.okButton):
            hidden.setVisible(False)
        self.applyButton.clicked.connect(self._on_apply)
        self.declineButton.clicked.connect(self._on_decline)
        self.neverButton.clicked.connect(self._on_never_ask)
        self.cancelButton.clicked.connect(self._on_cancel)
        self.okButton.clicked.connect(self.accept)

        self.shiftSpin.valueChanged.connect(self._update_preview)
        self.tzEdit.textChanged.connect(self._update_preview)
        self._update_preview()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        if self._auto_apply and self._worker is None:
            self._start_worker()

    @property
    def result_data(self) -> WaldoProcessResult:
        return self._result

    # ------------------------------------------------------------------
    # Correction parameters
    # ------------------------------------------------------------------

    def _parse_tz_input(self):
        """Return (tz_name, fixed_offset_h) from the editable field.

        Accepts an IANA zone name or a numeric UTC offset in hours.
        Returns (None, None) when the input is unusable.
        """
        return WaldoMetadataService.parse_timezone_text(self.tzEdit.text())

    def _update_preview(self):
        tz_name, fixed_offset = self._parse_tz_input()
        if tz_name is None and fixed_offset is None:
            self.previewLabel.setText(self.tr(
                "Enter a valid time zone (IANA name or UTC offset in hours)."))
            self.applyButton.setEnabled(False)
            return
        try:
            face_dt = datetime.strptime(self._proposal.sample_face, "%Y:%m:%d %H:%M:%S")
            corrected = WaldoMetadataService.compute_corrected_utc(
                face_dt, self.shiftSpin.value(), tz_name, fixed_offset)
            self.previewLabel.setText(self.tr(
                "{name}: camera says {before}  →  corrected {after}").format(
                    name=self._proposal.sample_name,
                    before=self._proposal.sample_face,
                    after=corrected.strftime("%Y-%m-%d %H:%M:%S UTC")))
            self.applyButton.setEnabled(True)
        except Exception:
            self.previewLabel.setText(self.tr("Correction preview unavailable."))
            self.applyButton.setEnabled(False)

    # ------------------------------------------------------------------
    # Buttons / worker
    # ------------------------------------------------------------------

    def _on_apply(self):
        tz_name, fixed_offset = self._parse_tz_input()
        if tz_name is None and fixed_offset is None:
            return
        self.remember_choice = self.rememberCheck.isChecked()
        self.accepted_face_shift_h = self.shiftSpin.value()
        self.accepted_tz_text = self.tzEdit.text().strip()
        self._start_worker()

    def _start_worker(self):
        tz_name, fixed_offset = self._parse_tz_input()
        if tz_name is None and fixed_offset is None:
            return
        for w in (self.introLabel, self.evidenceLabel, self.explainLabel,
                  self.formWidget, self.previewLabel, self.rememberCheck,
                  self.applyButton, self.declineButton, self.neverButton):
            w.setVisible(False)
        self.progressBar.setRange(0, max(1, len(self._image_paths)))
        self.progressBar.setValue(0)
        self.progressBar.setVisible(True)
        self.statusLabel.setText(self.tr("Stamping corrected capture times..."))
        self.statusLabel.setVisible(True)
        self.cancelButton.setVisible(True)

        worker = _ClockWorker(
            self._service, self._image_paths,
            float(self.shiftSpin.value()), tz_name, fixed_offset)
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
        if total > 0 and self.progressBar.maximum() != total:
            self.progressBar.setRange(0, total)
        self.progressBar.setValue(current)
        self.statusLabel.setText(status_text)

    def _on_finished(self, result: WaldoProcessResult):
        self._result = result
        self.applied = not result.cancelled
        self.statusLabel.setVisible(False)
        self.progressBar.setMaximum(max(1, self.progressBar.value()))
        self.progressBar.setValue(self.progressBar.maximum())

        lines = []
        lines.append(self.tr("Corrected:        {n}").format(n=result.processed))
        lines.append(self.tr("Already corrected: {n}").format(n=result.already_current))
        lines.append(self.tr("Errors:           {n}").format(n=len(result.errors)))
        if result.cancelled:
            lines.append("")
            lines.append(self.tr("Cancelled - remaining images are uncorrected."))
        for name, msg in result.errors[:20]:
            lines.append(f"  {name}: {msg}")
        self.summaryText.setPlainText("\n".join(lines))
        self.summaryText.setVisible(True)
        self.cancelButton.setVisible(False)
        self.okButton.setVisible(True)
        self.okButton.setDefault(True)
        self.okButton.setFocus()
