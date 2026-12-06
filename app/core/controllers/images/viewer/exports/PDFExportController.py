"""
PDFExportController - Handles PDF report generation for the image viewer.

This controller manages the export of flagged AOIs to PDF format with
background processing and progress tracking.
"""

from PySide6.QtWidgets import QFileDialog, QDialog, QMessageBox, QApplication, QWidget
from PySide6.QtCore import QThread, Signal
from core.views.images.viewer.dialogs.ExportProgressDialog import ExportProgressDialog
from helpers.TranslationMixin import TranslationMixin
from core.views.images.viewer.dialogs.PDFExportDialog import PDFExportDialog
from core.services import AOIDuplicateService
from core.services.export.ExportProvenanceService import ExportProvenance
from core.services.export.PdfGeneratorService import PdfGeneratorService, REPORT_POSITION, REPORT_WITHOUT_AOIS
from core.services.LoggerService import LoggerService
from helpers.ThreadHelper import release_when_finished


class PdfGenerationThread(QThread):
    """Thread for generating the PDF report."""
    success = Signal()  # Renamed from 'finished' to avoid conflict with QThread.finished
    canceled = Signal()
    errorOccurred = Signal(str)
    progressUpdated = Signal(int, int, str)  # current, total, message

    def __init__(self, pdf_generator, output_path):
        """Initializes the PdfGenerationThread.

        Args:
            pdf_generator (PdfGeneratorService): The PDF generator instance responsible for creating the report.
            output_path (str): The file path where the generated PDF will be saved.
        """
        super().__init__()
        self.pdf_generator = pdf_generator
        self.output_path = output_path
        self._is_canceled = False

    def run(self):
        """Executes the PDF generation process.

        Emits exactly one of ``success``, ``canceled`` or ``errorOccurred``,
        once the generator has stopped. A cancel is reported only after the
        generator has unwound - its temporary images removed and the
        half-built file discarded - so nothing is left for the controller to
        kill.
        """
        try:
            if self._is_canceled:
                self.canceled.emit()
                return

            # Define progress callback
            def progress_callback(current, total, message):
                if not self._is_canceled:
                    self.progressUpdated.emit(current, total, message)

            # Define cancel check
            def cancel_check():
                return self._is_canceled

            error_message = self.pdf_generator.generate_report(
                self.output_path,
                progress_callback=progress_callback,
                cancel_check=cancel_check
            )
            # generate_report returns quietly when cancelled; reporting that
            # as success told the operator a cancelled report had been saved.
            if self._is_canceled:
                self.canceled.emit()
            elif error_message:
                self.errorOccurred.emit(error_message)  # Emit error if there's an error message
            else:
                self.success.emit()  # Emit success if successful
        except Exception as e:
            if self._is_canceled:
                LoggerService().warning(f"PDF generation for {self.output_path} failed after a cancel: {e}")
                self.canceled.emit()
            else:
                self.errorOccurred.emit(str(e))  # Emit error if an exception occurs

    def cancel(self):
        """Ask the PDF generation to stop.

        Only sets the flag: the generator checks it between images, between
        AOIs and after every flowable of the build, and ``canceled`` is
        emitted from :meth:`run` once it has actually stopped.
        """
        self._is_canceled = True


class PDFExportController(TranslationMixin):
    """
    Controller for managing PDF export functionality.

    Handles the export of flagged AOIs to PDF format with background
    processing, progress tracking, and cancellation support.
    """

    def __init__(self, parent_widget, logger=None):
        """
        Initialize the PDF export controller.

        Args:
            parent_widget: The parent widget for dialogs
            logger: Optional logger instance for error reporting
        """
        self.parent = parent_widget
        self.logger = logger or LoggerService()
        self.pdf_thread = None
        self.progress_dialog = None
        # 'finished', 'cancelled' or 'error' once the current export reported
        self._outcome = None

    def export_pdf(self, images, flagged_aois):
        """
        Export flagged AOIs to PDF format.

        Args:
            images: List of image data dictionaries
            flagged_aois: Dictionary mapping image indices to sets of flagged AOI indices

        Returns:
            bool: True if export was initiated successfully, False otherwise
        """
        try:
            # Show settings dialog first
            settings_dialog = PDFExportDialog(self.parent)
            if settings_dialog.exec() != QDialog.Accepted:
                return False  # User cancelled

            # Get settings from dialog
            organization = settings_dialog.get_organization()
            search_name = settings_dialog.get_search_name()
            include_images_without_flagged_aois = settings_dialog.get_include_images_without_flagged_aois()
            map_tile_source = settings_dialog.get_map_tile_source()

            # Filter images based on user preference to check if there are any images to export
            original_images = images
            filtered_images = self._report_images(images, flagged_aois, include_images_without_flagged_aois)

            # Check if there are any images to export BEFORE showing file dialog
            if not filtered_images:
                if include_images_without_flagged_aois:
                    QMessageBox.warning(
                        self.parent,
                        self.tr("No Images to Export"),
                        self.tr(
                            "There are no images available to include in the PDF report.\n\n"
                            "All images may be hidden or there are no images in the dataset."
                        )
                    )
                else:
                    QMessageBox.warning(
                        self.parent,
                        self.tr("No Images to Export"),
                        self.tr(
                            "There are no images with flagged AOIs to include in the PDF report.\n\n"
                            "Please flag at least one AOI, or check 'Include images without flagged AOIs' "
                            "to include all images in the report."
                        )
                    )
                return False

            # Open file dialog for PDF export
            file_name, _ = QFileDialog.getSaveFileName(
                self.parent,
                self.tr("Save PDF File"),
                "",
                self.tr("PDF files (*.pdf)")
            )

            if not file_name:  # User cancelled
                return False

            # Create PDF generator with filtered images
            pdf_generator = PdfGeneratorService(
                self.parent,
                organization=organization,
                search_name=search_name,
                images=filtered_images,
                include_images_without_flagged_aois=include_images_without_flagged_aois,
                map_tile_source=map_tile_source,
            )

            # Store all images for map generation
            pdf_generator.all_images_for_map = original_images
            # Duplicates live outside the filtered copy; list them under their primary
            pdf_generator.duplicate_sightings = AOIDuplicateService.sightings_by_primary(original_images)
            # Read on the GUI thread: the version, the operator's altitude
            # override and terrain use are printed on the title page and the
            # override positions the AOIs.
            pdf_generator.provenance = ExportProvenance.from_viewer(self.parent)

            # Count the report's pages of work for the progress dialog
            total_aois = PdfGeneratorService.report_steps(filtered_images)

            # Validate parent widget - ensure it's a valid QWidget instance
            # This prevents access violations in test environments where the parent
            # might not be fully initialized or might be a mock object
            parent_widget = self.parent
            if parent_widget is not None:
                # Check if it's a valid QWidget and not deleted
                if not isinstance(parent_widget, QWidget):
                    parent_widget = None
                else:
                    # Additional check: ensure widget is not deleted
                    try:
                        # Try to access a property that requires valid widget
                        _ = parent_widget.isWidgetType()
                    except (RuntimeError, AttributeError):
                        # Widget has been deleted or is invalid
                        parent_widget = None

            # Create and show the progress dialog
            self.progress_dialog = ExportProgressDialog(
                parent_widget,
                title=self.tr("Generating PDF Report"),
                total_items=total_aois
            )
            self.progress_dialog.set_title(self.tr("Generating PDF Report..."))

            # Disconnect old thread signals if it exists
            if self.pdf_thread is not None:
                try:
                    self.pdf_thread.success.disconnect()
                    self.pdf_thread.canceled.disconnect()
                    self.pdf_thread.errorOccurred.disconnect()
                    self.pdf_thread.progressUpdated.disconnect()
                except Exception:
                    pass  # Ignore if already disconnected
                # A previous report may still be unwinding; dropping the last
                # reference to a running QThread aborts the process.
                release_when_finished(self.pdf_thread)

            # Create PDF generation thread
            self.pdf_thread = PdfGenerationThread(pdf_generator, file_name)

            # Connect signals
            self.pdf_thread.success.connect(self._on_pdf_generation_finished)
            self.pdf_thread.canceled.connect(self._on_pdf_generation_cancelled)
            self.pdf_thread.errorOccurred.connect(self._on_pdf_generation_error)
            self.pdf_thread.progressUpdated.connect(
                self._on_progress_updated
            )

            # Connect cancel button to thread
            self.progress_dialog.cancel_requested.connect(self.pdf_thread.cancel)

            self._outcome = None
            self.pdf_thread.start()

            # Show the progress dialog
            self.progress_dialog.show()
            QApplication.processEvents()  # Make dialog visible immediately

            # Block until the worker reports. A report that already finished
            # during processEvents() has closed the dialog; exec() would
            # reopen it with nothing left to close it.
            if self._outcome is None:
                self.progress_dialog.exec()

            return True

        except Exception as e:
            self.logger.error(f"Error generating PDF file: {str(e)}")
            self._show_error(
                self.tr("Failed to generate PDF file: {error}").format(error=str(e))
            )
            return False

    @staticmethod
    def _report_images(images, flagged_aois, include_images_without_flagged_aois):
        """The report's copies of the images, holding only what it reports.

        An image with flagged AOIs keeps just those. An image without any is
        included, when the operator asked for it, for itself: one page with
        the image and no AOI pages. It used to keep every one of its
        unflagged AOIs, each getting a page of its own - so asking for
        context buried the flagged detections among hundreds of unreviewed
        ones.

        Args:
            images (list[dict]): The viewer's images.
            flagged_aois (dict): Image index -> flagged AOI indices.
            include_images_without_flagged_aois (bool): The dialog option.

        Returns:
            list[dict]: Copies; the viewer's dicts are not changed.
        """
        report_images = []
        for idx, img in enumerate(images):
            if img.get("hidden", False):
                continue
            flagged_indices = flagged_aois.get(idx) or ()
            reported = [
                # Copies, stamped with their position so an AOI from results
                # predating AOI numbers is still named as the viewer names it
                dict(aoi, **{REPORT_POSITION: i})
                for i, aoi in enumerate(img.get('areas_of_interest', []))
                if i in flagged_indices
            ]
            if reported:
                img_copy = img.copy()
                img_copy['areas_of_interest'] = reported
                report_images.append(img_copy)
            elif include_images_without_flagged_aois:
                img_copy = img.copy()
                img_copy['areas_of_interest'] = []
                img_copy[REPORT_WITHOUT_AOIS] = True
                report_images.append(img_copy)
        return report_images

    def _on_progress_updated(self, current, total, message):
        """Handles progress updates from the PDF generation thread."""
        if self.progress_dialog:
            self.progress_dialog.update_progress(current, total, message)
            QApplication.processEvents()  # Keep UI responsive

    def _on_pdf_generation_finished(self):
        """Handles successful completion of PDF generation."""
        self._outcome = 'finished'
        if self.progress_dialog:
            self.progress_dialog.accept()
        QMessageBox.information(
            self.parent,
            self.tr("Success"),
            self.tr("PDF report generated successfully!")
        )

    def _on_pdf_generation_cancelled(self):
        """Handles cancellation of PDF generation.

        The worker reports a cancel only once it has stopped, so the thread is
        released, never terminated: ``terminate()`` killed it mid-write,
        leaving a truncated PDF and its temporary images behind, and could
        hang on a lock the dead thread held.
        """
        self._outcome = 'cancelled'
        release_when_finished(self.pdf_thread)
        # Close the progress dialog
        if self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()  # Close the dialog
        self._show_toast(self.tr("PDF export cancelled"), 3000, color="#FFA726")

    def _on_pdf_generation_error(self, error_message):
        """Handles errors during PDF generation."""
        self._outcome = 'error'
        if self.progress_dialog and self.progress_dialog.isVisible():
            self.progress_dialog.reject()  # Close the progress dialog
        self._show_error(
            self.tr("PDF generation failed: {error}").format(error=error_message)
        )

    def _show_toast(self, text, msec=3000, color="#00C853"):
        """Show a toast on the viewer, through its status controller.

        Returns:
            bool: True if a toast was shown.
        """
        status_controller = getattr(self.parent, 'status_controller', None)
        if status_controller is not None and hasattr(status_controller, 'show_toast'):
            status_controller.show_toast(text, msec, color=color)
            return True
        if hasattr(self.parent, '_show_toast'):
            self.parent._show_toast(text, msec, color)
            return True
        return False

    def _show_error(self, text):
        """Show an error message if the parent has this method."""
        if hasattr(self.parent, '_show_error'):
            self.parent._show_error(text)
        else:
            # Fallback to message box
            QMessageBox.critical(self.parent, self.tr("Error"), text)
