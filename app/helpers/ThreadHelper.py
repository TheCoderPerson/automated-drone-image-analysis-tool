"""Teardown for a QThread that outlived its wait()."""

from PySide6.QtCore import QObject, QThread, Qt, SIGNAL

# Threads whose wait() timed out, with the objects they are still using,
# held until they finish. Keyed by id(thread); see retire_running_thread.
_retired = {}


def retire_running_thread(thread, *companions) -> None:
    """Keep a QThread that is still running alive until it has finished.

    Call this instead of dropping the last reference when ``wait()`` timed
    out. PySide deletes an unparented QThread when its last Python reference
    goes, and if that happens before the thread has finished - the caller
    letting go, or a QThread subclass's own ``run()`` returning - Qt aborts
    the process with "QThread: Destroyed while thread is still running".
    That is a hard crash with nothing in adiat_logs.txt; it took down field
    sessions after an HDMI capture device hung in a native open.

    Args:
        thread: The QThread that did not stop in time.
        companions: Objects the thread is still using (e.g. a worker moved
            onto it) that must outlive it too.

    Everything is released on the main thread once ``finished`` has fired.
    """
    key = id(thread)
    _retired[key] = (thread, companions)

    def _release():
        if _retired.pop(key, None) is not None:
            thread.deleteLater()

    # By signature, not ``thread.finished``: several worker classes declare
    # their own ``finished = Signal(...)`` for "the work succeeded", which
    # shadows QThread's. That one never fires on a cancel or an error, and
    # fires *before* run() returns on success - releasing on it would either
    # leak the thread or delete it while it is still running.
    QObject.connect(thread, SIGNAL("finished()"), _release, Qt.QueuedConnection)
    if thread.isFinished():  # it finished between the timed-out wait and the connect
        _release()


def release_when_finished(thread, *companions) -> None:
    """Let go of a worker thread without blocking on it or killing it.

    For a thread that has been told to stop (or has reported its outcome) but
    may still be unwinding - closing files, removing a staging directory.
    ``QThread.terminate()`` would cut that short and can leave locks held;
    ``wait()`` would freeze the window for as long as it takes. A thread that
    is still running is parked with :func:`retire_running_thread` instead.

    Args:
        thread: The QThread to release, or None.
        companions: Objects the thread is still using.
    """
    if not isinstance(thread, QThread):  # None, or a stand-in with nothing to park
        return
    try:
        running = thread.isRunning()
    except RuntimeError:  # underlying C++ object already deleted
        return
    if running:
        retire_running_thread(thread, *companions)
