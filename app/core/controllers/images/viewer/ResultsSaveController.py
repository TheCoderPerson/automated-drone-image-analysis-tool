"""
ResultsSaveController - the single path for writing review changes to the results file.

Every review action (flag, comment, hide, duplicate mark, AOI create/delete,
alignment, grid marks) ends in a write of ADIAT_Data.xml. Each call site used
to carry its own handling for a failed write, and they disagreed: flags and
comments swallowed the error, so the viewer showed a change that was never on
disk, and hiding an image let the error escape into the application's
excepthook, which ends the process.

Policy, applied in one place:

* The change stays applied in the viewer. The whole document is written on
  every save, so the next save that succeeds also writes everything that
  failed before - nothing has to be rolled back or replayed.
* A failed write is logged with the file and the operation, and the user is
  told: a dialog for the first failure, a toast for each one after it until a
  save succeeds again (a dialog per key press would be unusable while a share
  is down).
* Until a save succeeds the controller reports unsaved changes, so the viewer
  can retry and ask before it closes.
"""

from PySide6.QtWidgets import QMessageBox, QWidget

from core.services.LoggerService import LoggerService
from helpers.TranslationMixin import TranslationMixin


class ResultsSaveController(TranslationMixin):
    """Writes the viewer's results file and reports failures to the user."""

    def __init__(self, parent_viewer):
        """
        Args:
            parent_viewer: The main Viewer instance (owns xml_service / xml_path).
        """
        self.parent = parent_viewer
        self.logger = LoggerService()
        self._unsaved_changes = False
        self._failure_reported = False

    @property
    def has_unsaved_changes(self):
        """True while a review change is shown in the viewer but not on disk."""
        return self._unsaved_changes

    def save(self, operation, notify=True):
        """Write the results file.

        Args:
            operation (str): What the write is for, for the log
                (e.g. "flagging AOI 12"). Not shown to the user.
            notify (bool): Tell the user when the write fails. False for
                best-effort housekeeping writes (backfills, relinked paths)
                whose loss costs nothing but a repeat on the next open; those
                are logged only and do not count as unsaved review changes.

        Returns:
            bool: True if the file was written.
        """
        xml_service = getattr(self.parent, 'xml_service', None)
        xml_path = getattr(self.parent, 'xml_path', None)
        if xml_service is None or not xml_path:
            self.logger.error(f"Cannot save results while {operation}: no results file is loaded")
            return False

        try:
            xml_service.save_xml_file(xml_path)
        except Exception as e:
            self.logger.error(f"Could not save results file {xml_path} while {operation}: {e}")
            if notify:
                self._unsaved_changes = True
                self._report_failure(xml_path, e)
            return False

        if self._unsaved_changes:
            # This write carried every change that failed before it.
            self.logger.info(f"Results file {xml_path} saved again; earlier unsaved changes are now on disk")
            self._toast(self.tr("Review changes saved"), 3000, "#00C853")
        self._unsaved_changes = False
        self._failure_reported = False
        return True

    def confirm_close(self):
        """Give unsaved changes a last chance before the viewer closes.

        Returns:
            bool: True if the viewer may close (nothing unsaved, the retry
            worked, or the user chose to discard the changes).
        """
        if not self._unsaved_changes:
            return True
        if self.save("closing the viewer", notify=False):
            return True
        reply = QMessageBox.question(
            self._dialog_parent(),
            self.tr("Unsaved Review Changes"),
            self.tr(
                "Some review changes could not be saved to the results file:\n\n"
                "{path}\n\n"
                "If you close the viewer now they will be lost.\n\n"
                "Close anyway?"
            ).format(path=getattr(self.parent, 'xml_path', '')),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return False
        # Discarded by choice: a second close of the same (now hidden) viewer
        # - MainWindow closes the old viewer before opening another - must not
        # ask again.
        self._unsaved_changes = False
        return True

    def _report_failure(self, xml_path, error):
        """Tell the user a save failed: a dialog first, toasts while it lasts."""
        if self._failure_reported:
            self._toast(
                self.tr("Not saved - the results file cannot be written"), 5000, "#F44336")
            return
        self._failure_reported = True
        QMessageBox.warning(
            self._dialog_parent(),
            self.tr("Changes Not Saved"),
            self.tr(
                "ADIAT could not write the results file:\n\n"
                "{path}\n\n"
                "{error}\n\n"
                "Your change is still shown in the viewer but is not saved. "
                "ADIAT will try again with your next change and will tell you "
                "when saving works again."
            ).format(path=xml_path, error=error)
        )

    def _dialog_parent(self):
        """The viewer as a dialog parent, or None for a stand-in (tests)."""
        return self.parent if isinstance(self.parent, QWidget) else None

    def _toast(self, text, msec, color):
        status_controller = getattr(self.parent, 'status_controller', None)
        if status_controller is not None:
            status_controller.show_toast(text, msec, color=color)
