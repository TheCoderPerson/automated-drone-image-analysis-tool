"""Tests for ExportOptionsService: remembered Map Export and ZIP choices."""

import json

from core.services.export.ExportOptionsService import (
    ExportOptionsService, MAP_EXPORT_DEFAULTS, MAP_EXPORT_SETTING,
    ZIP_EXPORT_DEFAULTS, ZIP_EXPORT_SETTING)


class DictSettings:
    """SettingsService stand-in: never touches the real QSettings."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def get_setting(self, name, default_value=None):
        return self.values.get(name, default_value)

    def set_setting(self, name, value):
        self.values[name] = value


def test_first_run_gets_the_defaults_with_unflagged_images_off():
    service = ExportOptionsService(DictSettings())

    assert service.load_map_options() == MAP_EXPORT_DEFAULTS
    assert service.load_map_options()['include_images_without_flagged_aois'] is False
    assert service.load_zip_options() == ZIP_EXPORT_DEFAULTS


def test_map_options_round_trip():
    settings = DictSettings()
    service = ExportOptionsService(settings)
    chosen = dict(MAP_EXPORT_DEFAULTS, export_type='caltopo', include_coverage=False,
                  include_images_without_flagged_aois=True, aoi_photo_mode='both')

    service.save_map_options(chosen)

    assert json.loads(settings.values[MAP_EXPORT_SETTING])['export_type'] == 'caltopo'
    assert ExportOptionsService(settings).load_map_options() == chosen


def test_zip_options_round_trip():
    settings = DictSettings()
    ExportOptionsService(settings).save_zip_options(
        {'export_mode': 'results_only', 'include_images_without_flagged_aois': True})

    assert ExportOptionsService(settings).load_zip_options() == {
        'export_mode': 'results_only', 'include_images_without_flagged_aois': True}


def test_invalid_stored_values_fall_back_to_defaults():
    """Another version's (or a hand-edited) value never breaks the dialog."""
    settings = DictSettings({MAP_EXPORT_SETTING: json.dumps({
        'export_type': 'shapefile',          # unknown choice
        'include_coverage': 'yes',           # wrong type
        'include_pod': True,                 # valid
        'future_option': 1,                  # unknown key
    })})

    options = ExportOptionsService(settings).load_map_options()

    assert options['export_type'] == 'kml'
    assert options['include_coverage'] is True
    assert options['include_pod'] is True
    assert 'future_option' not in options


def test_unreadable_stored_options_fall_back_to_defaults():
    settings = DictSettings({ZIP_EXPORT_SETTING: '{not json'})

    assert ExportOptionsService(settings).load_zip_options() == ZIP_EXPORT_DEFAULTS


def test_saving_something_that_is_not_options_is_ignored():
    """A stand-in dialog (a test mock) must not write garbage to settings."""
    settings = DictSettings()
    service = ExportOptionsService(settings)

    service.save_map_options(object())
    service.save_map_options({'include_pod': object()})

    assert MAP_EXPORT_SETTING not in settings.values or \
        json.loads(settings.values[MAP_EXPORT_SETTING]) == MAP_EXPORT_DEFAULTS


def test_a_settings_failure_is_logged_not_raised():
    class Broken:
        def get_setting(self, *args):
            raise RuntimeError("locked")

        def set_setting(self, *args):
            raise RuntimeError("locked")

    service = ExportOptionsService(Broken())

    assert service.load_map_options() == MAP_EXPORT_DEFAULTS
    service.save_map_options(MAP_EXPORT_DEFAULTS)  # does not raise
