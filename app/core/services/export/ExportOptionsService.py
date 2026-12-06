"""
ExportOptionsService - remembers what the operator last chose in an export dialog.

The PDF dialog has always remembered its options (``PDFSettingsService``);
the Map Export and ZIP dialogs reset to their defaults every time, so an
operator exporting after each sortie re-made the same choices on every run
and an unnoticed default ("Include images without flagged AOIs" was on in
Map Export, off everywhere else) went out with the export.

Options are stored as one JSON object per dialog in the application
settings, under stable keys. Reading is defensive: an unknown key is
ignored, a value of the wrong type or outside its allowed choices falls back
to the default, so a settings file written by another ADIAT version never
breaks the dialog.
"""

import json

from core.services.LoggerService import LoggerService

MAP_EXPORT_SETTING = 'MapExportOptions'
ZIP_EXPORT_SETTING = 'ZipExportOptions'

# Defaults are the dialogs' own first-run state. "Include images without
# flagged AOIs" is off in every export dialog.
MAP_EXPORT_DEFAULTS = {
    'export_type': 'kml',
    'include_locations': True,
    'include_flagged_aois': True,
    'include_coverage': True,
    'include_images_without_flagged_aois': False,
    'include_pod': False,
    'show_pod_on_map': True,
    'include_images': True,
    'aoi_photo_mode': 'full',
}
MAP_EXPORT_CHOICES = {
    'export_type': ('kml', 'caltopo'),
    'aoi_photo_mode': ('full', 'thumbnail', 'both'),
}

ZIP_EXPORT_DEFAULTS = {
    'export_mode': 'native',
    'include_images_without_flagged_aois': False,
}
ZIP_EXPORT_CHOICES = {
    'export_mode': ('native', 'augmented', 'results_only'),
}


class ExportOptionsService:
    """Load and save the Map Export and ZIP dialog options."""

    def __init__(self, settings_service=None, logger=None):
        """
        Args:
            settings_service: Object with ``get_setting``/``set_setting``
                (SettingsService). Created on first use when omitted.
            logger: Optional LoggerService.
        """
        self._settings_service = settings_service
        self.logger = logger or LoggerService()

    def _settings(self):
        if self._settings_service is None:
            from core.services.SettingsService import SettingsService
            self._settings_service = SettingsService()
        return self._settings_service

    def load_map_options(self):
        """The Map Export options to start the dialog with.

        Returns:
            dict: Every key of ``MAP_EXPORT_DEFAULTS``.
        """
        return self._load(MAP_EXPORT_SETTING, MAP_EXPORT_DEFAULTS, MAP_EXPORT_CHOICES)

    def save_map_options(self, options):
        """Remember the Map Export options the operator accepted.

        Args:
            options (dict): As returned by ``MapExportDialog.get_options()``.
        """
        self._save(MAP_EXPORT_SETTING, options, MAP_EXPORT_DEFAULTS, MAP_EXPORT_CHOICES)

    def load_zip_options(self):
        """The ZIP export options to start the dialog with.

        Returns:
            dict: Every key of ``ZIP_EXPORT_DEFAULTS``.
        """
        return self._load(ZIP_EXPORT_SETTING, ZIP_EXPORT_DEFAULTS, ZIP_EXPORT_CHOICES)

    def save_zip_options(self, options):
        """Remember the ZIP export options the operator accepted.

        Args:
            options (dict): As returned by ``ZipExportDialog.get_options()``.
        """
        self._save(ZIP_EXPORT_SETTING, options, ZIP_EXPORT_DEFAULTS, ZIP_EXPORT_CHOICES)

    @staticmethod
    def _valid(key, value, defaults, choices):
        """Whether *value* may be stored or restored under *key*."""
        default = defaults[key]
        if isinstance(default, bool):
            return isinstance(value, bool)
        if key in choices:
            return value in choices[key]
        return isinstance(value, type(default))

    def _clean(self, options, defaults, choices):
        """Defaults overlaid with every valid entry of *options*."""
        cleaned = dict(defaults)
        if isinstance(options, dict):
            for key in defaults:
                if key in options and self._valid(key, options[key], defaults, choices):
                    cleaned[key] = options[key]
        return cleaned

    def _load(self, setting, defaults, choices):
        try:
            raw = self._settings().get_setting(setting, None)
        except Exception as e:
            self.logger.warning(f"Could not read export options '{setting}': {e}")
            return dict(defaults)
        if not raw:
            return dict(defaults)
        try:
            stored = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError) as e:
            self.logger.warning(f"Ignoring unreadable export options '{setting}': {e}")
            return dict(defaults)
        return self._clean(stored, defaults, choices)

    def _save(self, setting, options, defaults, choices):
        if not isinstance(options, dict):
            return
        try:
            self._settings().set_setting(
                setting, json.dumps(self._clean(options, defaults, choices), sort_keys=True))
        except Exception as e:
            self.logger.warning(f"Could not save export options '{setting}': {e}")
