"""
MapExportDialog - Dialog for selecting map export options.

Allows users to choose between KML file export or CalTopo export,
and select which data to include (drone locations, flagged AOIs, coverage area).
"""

from PySide6.QtWidgets import QDialog

from core.views.images.viewer.ui.MapExportDialog_ui import Ui_MapExportDialog
from helpers.TranslationMixin import TranslationMixin


class MapExportDialog(TranslationMixin, QDialog, Ui_MapExportDialog):
    """
    Dialog for configuring map export options.

    Provides options to:
    - Choose export type (KML file or CalTopo)
    - Select what data to include (drone locations, flagged AOIs, coverage area)

    The layout lives in resources/views/images/viewer/MapExportDialog.ui.
    """

    def __init__(self, parent=None):
        """
        Initialize the map export dialog.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self.setupUi(self)
        self.export_type_group.setId(self.kml_radio, 0)
        self.export_type_group.setId(self.caltopo_radio, 1)

        # Items carry stable values; only the labels are translated.
        self.aoi_photo_mode.addItem(self.tr("Large Image (with zoom insets)"), 'full')
        self.aoi_photo_mode.addItem(self.tr("AOI Thumbnail Only"), 'thumbnail')
        self.aoi_photo_mode.addItem(self.tr("Both"), 'both')
        self.aoi_photo_mode.setCurrentIndex(0)  # Default: large multi-zoom image

        # Connect export type changes to enable/disable CalTopo options
        self.kml_radio.toggled.connect(self._on_export_type_changed)
        self.caltopo_radio.toggled.connect(self._on_export_type_changed)

        # The AOI photo choice only matters when photos and flagged AOIs are exported
        self.include_images.toggled.connect(self._on_aoi_photo_options_changed)
        self.include_flagged_aois.toggled.connect(self._on_aoi_photo_options_changed)

        # "Include images without flagged AOIs" only applies to location markers
        self.include_locations.toggled.connect(self._on_locations_changed)

        self._on_export_type_changed()  # Set initial state
        self._on_locations_changed()
        self._apply_translations()

    def get_export_type(self):
        """
        Get the selected export type.

        Returns:
            str: 'kml' or 'caltopo'
        """
        return 'kml' if self.kml_radio.isChecked() else 'caltopo'

    def should_include_locations(self):
        """
        Check if drone/image locations should be included.

        Returns:
            bool: True if locations should be included
        """
        return self.include_locations.isChecked()

    def should_include_flagged_aois(self):
        """
        Check if flagged AOIs should be included.

        Returns:
            bool: True if flagged AOIs should be included
        """
        return self.include_flagged_aois.isChecked()

    def should_include_coverage(self):
        """
        Check if coverage area should be included.

        Returns:
            bool: True if coverage area should be included
        """
        return self.include_coverage.isChecked()

    def should_include_images(self):
        """
        Check if images should be included (CalTopo only).

        Returns:
            bool: True if images should be uploaded to CalTopo markers
        """
        return self.include_images.isChecked()

    def get_aoi_photo_mode(self):
        """
        Get the photo mode to use for flagged AOI markers (CalTopo only).

        Returns:
            str: 'full' for the large multi-zoom composite (same image as the PDF
                 report), 'thumbnail' for a zoomed crop centered on the AOI, or
                 'both' to upload each.
        """
        return self.aoi_photo_mode.currentData() or 'full'

    def should_include_images_without_flagged_aois(self):
        """
        Check if images without flagged AOIs should be included in location exports.

        Returns:
            bool: True if images without flagged AOIs should be included
        """
        return self.include_images_without_flagged_aois.isChecked()

    def should_include_pod(self):
        """
        Check if the POD coverage heatmap should be computed.

        Returns:
            bool: True if the POD pass should run and write outputs
        """
        return self.include_pod.isChecked()

    def should_show_pod_on_map(self):
        """
        Check if the POD result should be shown on the viewer map when complete.

        Returns:
            bool: True if POD is enabled and the show-on-map option is set
        """
        return self.include_pod.isChecked() and self.show_pod_on_map.isChecked()

    def get_options(self):
        """Every choice in the dialog, for the controller to remember.

        Raw widget states, including options disabled by another choice, so
        the dialog reopens exactly as it was left.

        Returns:
            dict: Stable keys (see ExportOptionsService.MAP_EXPORT_DEFAULTS).
        """
        return {
            'export_type': self.get_export_type(),
            'include_locations': self.include_locations.isChecked(),
            'include_flagged_aois': self.include_flagged_aois.isChecked(),
            'include_coverage': self.include_coverage.isChecked(),
            'include_images_without_flagged_aois': self.include_images_without_flagged_aois.isChecked(),
            'include_pod': self.include_pod.isChecked(),
            'show_pod_on_map': self.show_pod_on_map.isChecked(),
            'include_images': self.include_images.isChecked(),
            'aoi_photo_mode': self.get_aoi_photo_mode(),
        }

    def set_options(self, options):
        """Start the dialog from remembered choices.

        Args:
            options (dict): As returned by :meth:`get_options`; missing keys
                keep the dialog's defaults.
        """
        if not isinstance(options, dict):
            return
        if options.get('export_type') == 'caltopo':
            self.caltopo_radio.setChecked(True)
        elif options.get('export_type') == 'kml':
            self.kml_radio.setChecked(True)
        checkboxes = {
            'include_locations': self.include_locations,
            'include_flagged_aois': self.include_flagged_aois,
            'include_coverage': self.include_coverage,
            'include_images_without_flagged_aois': self.include_images_without_flagged_aois,
            'include_pod': self.include_pod,
            'show_pod_on_map': self.show_pod_on_map,
            'include_images': self.include_images,
        }
        for key, checkbox in checkboxes.items():
            if isinstance(options.get(key), bool):
                checkbox.setChecked(options[key])
        index = self.aoi_photo_mode.findData(options.get('aoi_photo_mode'))
        if index >= 0:
            self.aoi_photo_mode.setCurrentIndex(index)
        # Dependent enable states follow the restored choices
        self.show_pod_on_map.setEnabled(self.include_pod.isChecked())
        self._on_export_type_changed()
        self._on_locations_changed()

    def _on_export_type_changed(self):
        """Handle export type radio button changes."""
        is_caltopo = self.caltopo_radio.isChecked()
        self.include_images.setEnabled(is_caltopo)
        self.caltopo_options_group.setEnabled(is_caltopo)
        self._on_aoi_photo_options_changed()

    def _on_aoi_photo_options_changed(self):
        """Enable the AOI photo choice only when AOI photos will actually be uploaded."""
        enabled = (
            self.caltopo_radio.isChecked()
            and self.include_images.isChecked()
            and self.include_flagged_aois.isChecked()
        )
        self.aoi_photo_mode.setEnabled(enabled)
        self.aoi_photo_label.setEnabled(enabled)

    def _on_locations_changed(self):
        """Handle locations checkbox changes to enable/disable related option."""
        is_locations_checked = self.include_locations.isChecked()
        self.include_images_without_flagged_aois.setEnabled(is_locations_checked)
