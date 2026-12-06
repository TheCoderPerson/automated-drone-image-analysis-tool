"""
WaldoPrePassDialog - Modal progress dialog for the WALDO metadata pre-pass.

Spawns a QThread that runs WaldoMetadataService.process_folder. Shows a
progress bar with the current filename, then transitions to a summary
panel listing processed/already-current/error counts.
"""

from typing import List

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QWidget

from core.views.images.viewer.dialogs.WaldoWorkerDialog import WaldoWorkerDialog
from core.views.images.viewer.ui.WaldoPrePassDialog_ui import Ui_WaldoPrePassDialog

from core.services.waldo import (
    WaldoMetadataService,
    WaldoProcessResult,
)


class _WaldoWorker(QThread):
    progress = Signal(int, int, str)
    finished_with_result = Signal(object)

    def __init__(self, service: WaldoMetadataService, image_paths: List[str]):
        super().__init__()
        self._service = service
        self._image_paths = image_paths
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            result = self._service.process_folder(
                self._image_paths,
                progress_cb=lambda i, n, name: self.progress.emit(i, n, name),
                cancel_cb=lambda: self._cancelled,
            )
        except Exception as e:
            result = WaldoProcessResult()
            result.errors.append(("<service>", f"{e!r}"))
        self.finished_with_result.emit(result)


class WaldoPrePassDialog(WaldoWorkerDialog, Ui_WaldoPrePassDialog):
    """Modal dialog driving the WALDO pre-pass on a folder of images.

    Esc / close / Cancel request cancellation and the dialog closes once the
    worker has exited (see WaldoWorkerDialog), so ``result_data`` always
    describes what was actually written.
    """

    def __init__(self, parent, service: WaldoMetadataService, image_paths: List[str]):
        if parent is not None and not isinstance(parent, QWidget):
            parent = None
        super().__init__(parent)
        self.setupUi(self)  # resources/views/images/viewer/WaldoPrePassDialog.ui
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._service = service
        self._image_paths = image_paths
        self._result: WaldoProcessResult = WaldoProcessResult()
        self._prepass_worker = _WaldoWorker(service, image_paths)

        self.progressBar.setMaximum(max(1, len(image_paths)))
        self.summaryText.setVisible(False)
        self.okButton.setVisible(False)
        self.cancelButton.clicked.connect(self._on_cancel)
        self.okButton.clicked.connect(self.accept)

        self._prepass_worker.progress.connect(self._on_progress)
        self._prepass_worker.finished_with_result.connect(self._on_finished)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        if self._worker is None:
            self._launch_worker(self._prepass_worker)

    @property
    def result_data(self) -> WaldoProcessResult:
        return self._result

    # ------------------------------------------------------------------
    # Worker callbacks
    # ------------------------------------------------------------------

    def _on_progress(self, current: int, total: int, status_text: str):
        # total == 0 is the worker's signal that this is an indeterminate phase
        # (e.g. loading the EGM96 grid). Switch the bar to busy mode and just
        # show the phase description; otherwise tick determinate progress.
        if total == 0:
            if self.progressBar.maximum() != 0 or self.progressBar.minimum() != 0:
                self.progressBar.setRange(0, 0)
        else:
            if self.progressBar.minimum() != 0 or self.progressBar.maximum() != total:
                self.progressBar.setRange(0, total)
            self.progressBar.setValue(current)
        self.currentLabel.setText(status_text)

    def _on_finished(self, result: WaldoProcessResult):
        self._result = result
        self.titleLabel.setText(
            self.tr("WALDO Pre-Pass Complete") if not result.cancelled
            else self.tr("WALDO Pre-Pass Cancelled")
        )
        self.currentLabel.setVisible(False)
        self.progressBar.setMaximum(max(1, self.progressBar.value()))
        self.progressBar.setValue(self.progressBar.maximum())

        lines = []
        lines.append(self.tr("Processed:        {n}").format(n=result.processed))
        lines.append(self.tr("Already up-to-date: {n}").format(n=result.already_current))
        lines.append(self.tr("Skipped (non-WALDO): {n}").format(n=result.skipped))
        lines.append(self.tr("Errors:           {n}").format(n=len(result.errors)))
        notes = getattr(result, 'notes', None) or []
        for msg in notes:
            lines.append(f"  {msg}")
        warnings = getattr(result, 'warnings', None) or []
        if warnings:
            lines.append("")
            lines.append(self.tr("⚠ Metadata warnings:"))
            for msg in warnings:
                lines.append(f"  {msg}")
        if result.errors:
            lines.append("")
            lines.append(self.tr("Per-image errors:"))
            for name, msg in result.errors:
                lines.append(f"  {name}: {msg}")
        self.summaryText.setPlainText("\n".join(lines))
        self.summaryText.setVisible(True)
        self.cancelButton.setVisible(False)
        self.okButton.setVisible(True)
        self.okButton.setDefault(True)
        self.okButton.setFocus()
        self.adjustSize()

    def _on_cancel(self):
        self._request_cancel()

    def _request_cancel(self):
        super()._request_cancel()
        self.cancelButton.setEnabled(False)
        self.cancelButton.setText(self.tr("Cancelling..."))
        self.currentLabel.setText(self.tr("Cancellation requested..."))
