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
