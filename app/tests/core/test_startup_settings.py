"""Startup normalisation of persisted settings (app/__main__.py)."""

import importlib.util
import os

import pytest

_MAIN = os.path.join(os.path.dirname(__file__), '..', '..', '__main__.py')


@pytest.fixture(scope='module')
def startup():
    spec = importlib.util.spec_from_file_location('adiat_startup_under_test', _MAIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Settings:
    store = {}

    def __init__(self):
        pass

    def get_setting(self, key, default=None):
        return type(self).store.get(key, default)

    def set_setting(self, key, value):
        type(self).store[key] = value


@pytest.mark.parametrize('stored, expected', [
    (None, 'Feet'), ('', 'Feet'), (42, 'Feet'), ('furlongs', 'Feet'),
    ('Feet', 'Feet'), ('Meters', 'Meters'),
    ('ft', 'Feet'), ('m', 'Meters'),
    # Labels the Preferences dialog stored under a translated UI. They used
    # to be reset to 'Feet' - turning every Spanish, Italian or Dutch
    # operator who had chosen metres back to feet on the next start.
    ('Metros', 'Meters'), ('Metri', 'Meters'), ('Meter', 'Meters'),
    ('Pies', 'Feet'), ('Piedi', 'Feet'), ('Voet', 'Feet'),
])
def test_distance_unit_is_normalised_at_startup(startup, monkeypatch, stored, expected):
    _Settings.store = {'DistanceUnit': stored} if stored is not None else {}
    monkeypatch.setattr(startup, 'SettingsService', _Settings)

    startup.initialize_default_settings()

    assert _Settings.store['DistanceUnit'] == expected


@pytest.mark.parametrize('setting, stored, expected', [
    # Missing, unusable or unrecognisable: the default.
    ('Theme', None, 'Dark'), ('Theme', 7, 'Dark'), ('Theme', 'Sepia', 'Dark'),
    ('PositionFormat', None, 'Lat/Long - Decimal Degrees'),
    ('PositionFormat', 'MGRS', 'Lat/Long - Decimal Degrees'),
    ('TemperatureUnit', None, 'Fahrenheit'), ('TemperatureUnit', 'Kelvin', 'Fahrenheit'),
    # Keys stay as they are.
    ('Theme', 'Light', 'Light'), ('Theme', 'Dark', 'Dark'),
    ('PositionFormat', 'UTM', 'UTM'),
    ('PositionFormat', 'Lat/Long - Degrees, Minutes, Seconds', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('TemperatureUnit', 'Celsius', 'Celsius'),
    # Labels a translated Preferences dialog stored. A stored "Claro" used
    # to start the app in the dark theme; a stored "Lat/Lon - Grados,
    # minutos, segundos" matched no format anywhere.
    ('Theme', 'Claro', 'Light'), ('Theme', 'Scuro', 'Dark'), ('Theme', 'Licht', 'Light'),
    ('PositionFormat', 'Lat/Lon - Grados, minutos, segundos', 'Lat/Long - Degrees, Minutes, Seconds'),
    ('PositionFormat', 'Lat/Long - Gradi Decimali', 'Lat/Long - Decimal Degrees'),
    ('PositionFormat', 'Lat/Long - graden, minuten, seconden', 'Lat/Long - Degrees, Minutes, Seconds'),
])
def test_combo_settings_are_normalised_at_startup(startup, monkeypatch, setting, stored, expected):
    _Settings.store = {setting: stored} if stored is not None else {}
    monkeypatch.setattr(startup, 'SettingsService', _Settings)

    startup.initialize_default_settings()

    assert _Settings.store[setting] == expected


def test_startup_does_not_rewrite_settings_that_are_already_keys(startup, monkeypatch):
    keys = {'Theme': 'Light', 'PositionFormat': 'UTM', 'TemperatureUnit': 'Celsius', 'DistanceUnit': 'Meters'}
    writes = []

    class _Recording(_Settings):
        def set_setting(self, key, value):
            writes.append(key)
            super().set_setting(key, value)

    _Settings.store = dict(keys, MaxAOIs=100, AOIRadius=15, AutoCheckForUpdates=True)
    monkeypatch.setattr(startup, 'SettingsService', _Recording)

    startup.initialize_default_settings()

    assert not set(writes) & set(keys)
