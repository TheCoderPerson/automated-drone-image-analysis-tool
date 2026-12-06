"""ZipExportDialog - Dialog to choose what a ZIP export bundles.

Layout lives in resources/views/images/viewer/ZipExportDialog.ui.
"""

from PySide6.QtWidgets import QDialog

from core.views.images.viewer.ui.ZipExportDialog_ui import Ui_ZipExportDialog
from helpers.TranslationMixin import TranslationMixin


class ZipExportDialog(TranslationMixin, QDialog, Ui_ZipExportDialog):
    """Dialog for choosing ZIP export mode."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setupUi(self)
        self._apply_translations()

        # Results-only always carries the complete results file, so the
        # flagged-AOI image filter does not apply to it.
        self.results_only_radio.toggled.connect(
            lambda checked: self.include_no_flagged_checkbox.setEnabled(not checked))

    def get_export_mode(self):
        if self.results_only_radio.isChecked():
            return 'results_only'
        return 'augmented' if self.augmented_radio.isChecked() else 'native'

    def should_include_images_without_flagged_aois(self):
        """Return whether to include images without flagged AOIs."""
        return self.include_no_flagged_checkbox.isChecked()

    def get_options(self):
        """Every choice in the dialog, for the controller to remember.

        Returns:
            dict: Stable keys (see ExportOptionsService.ZIP_EXPORT_DEFAULTS).
        """
        return {
            'export_mode': self.get_export_mode(),
            'include_images_without_flagged_aois': self.include_no_flagged_checkbox.isChecked(),
        }

    def set_options(self, options):
        """Start the dialog from remembered choices.

        Args:
            options (dict): As returned by :meth:`get_options`.
        """
        if not isinstance(options, dict):
            return
        radios = {
            'native': self.native_radio,
            'augmented': self.augmented_radio,
            'results_only': self.results_only_radio,
        }
        radio = radios.get(options.get('export_mode'))
        if radio is not None:
            radio.setChecked(True)
        if isinstance(options.get('include_images_without_flagged_aois'), bool):
            self.include_no_flagged_checkbox.setChecked(options['include_images_without_flagged_aois'])
        self.include_no_flagged_checkbox.setEnabled(not self.results_only_radio.isChecked())
