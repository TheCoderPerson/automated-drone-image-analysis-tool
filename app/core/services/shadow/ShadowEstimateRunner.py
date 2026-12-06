"""Run shadow-height estimates off the GUI thread.

An estimate reads the image's EXIF and XMP, then projects both clicks to the
ground through the DEM - which fetches terrain tiles over the network on a
cold cache. On the GUI thread that froze the viewer for as long as the fetch
took, with the Measure dialog unable even to say it was working.

The projection already runs off the GUI thread elsewhere
(``NeighborSearchWorker``); this follows the same rules: results come back
through a queued signal to a QObject receiver, and every request carries an
id so a late result for a measurement the operator has already abandoned is
recognised as stale rather than drawn.
"""

import itertools

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from core.services.LoggerService import LoggerService


class ShadowEstimateRunner(QObject):
    """Runs shadow estimates on a small private thread pool.

    One instance lives for the whole process (:meth:`instance`) and is never
    deleted, so a worker can always emit on it however long it runs and
    whatever has happened meanwhile to the dialog that asked. A dialog keeps
    the id of the request it is waiting for and ignores every other.
    """

    # request id, then the ShadowHeightResult - or the exception the
    # estimate raised, so the receiver can report it instead of waiting
    # forever.
    finished = Signal(int, object)

    _instance = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ids = itertools.count(1)
        # Private, so thumbnail or analysis work queued on the global pool
        # cannot hold an operator's click behind it.
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)

    @classmethod
    def instance(cls):
        """The process-wide runner. First call must be on the GUI thread."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def submit(self, estimate, *args, **kwargs) -> int:
        """Queue ``estimate(*args, **kwargs)`` and return its request id."""
        request_id = next(self._ids)
        self._pool.start(_EstimateTask(self, request_id, estimate, args, kwargs))
        return request_id

    def wait_for_done(self, msecs=-1) -> bool:
        """Block until every queued estimate has finished (tests, shutdown)."""
        return self._pool.waitForDone(msecs)


class _EstimateTask(QRunnable):
    """One estimate, run on the runner's pool."""

    def __init__(self, runner, request_id, estimate, args, kwargs):
        super().__init__()
        self._runner = runner
        self._request_id = request_id
        self._estimate = estimate
        self._args = args
        self._kwargs = kwargs

    def run(self):
        try:
            result = self._estimate(*self._args, **self._kwargs)
        except Exception as exc:  # reported to the receiver, never swallowed
            LoggerService().error(f"Shadow height estimate failed: {exc}")
            result = exc
        self._runner.finished.emit(self._request_id, result)
