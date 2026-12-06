"""
WaldoWorkerDialog - Shared lifecycle for the WALDO dialogs that run a worker.

The WALDO pre-pass, clock-correction and flight-log dialogs each run a
QThread that rewrites the operator's original images. Closing the dialog
must never leave that thread writing in the background: the caller's next
stage (clock correction after the pre-pass, the flight log after the clock)
starts as soon as ``exec()`` returns and would stamp the same files
concurrently, and a caller that reads ``result_data`` would see an empty,
not-cancelled result.

So every way out of the dialog - Esc, the window's close button, Cancel,
and any internal ``reject()``/``accept()`` - goes through one rule: while a
worker thread is alive, request cancellation and close only once the
thread's ``finished`` signal reports it has exited. That is an event, not a
timed wait (CLAUDE.md 2.9): the previous ``closeEvent`` waited a fixed 2 s
and Esc skipped even that.
"""

from typing import List, Optional

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QDialog

from helpers.TranslationMixin import TranslationMixin


class WaldoWorkerDialog(TranslationMixin, QDialog):
    """QDialog base that never closes while one of its workers still runs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: Optional[QThread] = None
        # Every worker started, until its thread has finished. Holding the
        # reference also keeps a finishing QThread from being destroyed
        # while it still runs when the dialog moves on to the next phase.
        self._live_workers: List[QThread] = []
        self._pending_close: Optional[str] = None  # 'accept' | 'reject'

    # ------------------------------------------------------------------
    # Worker bookkeeping
    # ------------------------------------------------------------------

    def _launch_worker(self, worker: QThread):
        """Start ``worker`` as the dialog's current worker."""
        self._worker = worker
        self._live_workers.append(worker)
        worker.finished.connect(lambda w=worker: self._on_worker_thread_finished(w))
        worker.start()

    def worker_running(self) -> bool:
        return any(w.isRunning() for w in self._live_workers)

    def _on_worker_thread_finished(self, worker: QThread):
        if worker in self._live_workers:
            self._live_workers.remove(worker)
        if self._pending_close is not None and not self.worker_running():
            action, self._pending_close = self._pending_close, None
            if action == 'accept':
                QDialog.accept(self)
            else:
                QDialog.reject(self)

    def _request_cancel(self):
        """Ask every live worker to stop; subclasses update their UI here."""
        for worker in self._live_workers:
            if worker.isRunning():
                cancel = getattr(worker, 'cancel', None)
                if cancel is not None:
                    cancel()

    # ------------------------------------------------------------------
    # Closing
    # ------------------------------------------------------------------

    def finish_when_idle(self, accept: bool):
        """accept()/reject() now, or as soon as every worker thread exits."""
        if self.worker_running():
            self._pending_close = 'accept' if accept else 'reject'
            return
        if accept:
            QDialog.accept(self)
        else:
            QDialog.reject(self)

    def accept(self):
        self.finish_when_idle(True)

    def reject(self):
        """Esc and the close button land here (QDialog routes both to reject)."""
        if self.worker_running():
            self._pending_close = 'reject'
            self._request_cancel()
            return
        QDialog.reject(self)

    def closeEvent(self, event):
        if self.worker_running():
            self._pending_close = 'reject'
            self._request_cancel()
            event.ignore()
            return
        super().closeEvent(event)
