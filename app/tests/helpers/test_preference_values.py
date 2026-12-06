"""PreferenceValues: stable keys for the Theme, PositionFormat and TemperatureUnit settings.

Besides the normalizers themselves, two guards tie the keys to the files they
mirror: the key order must match the items in Preferences.ui (the dialog
attaches keys by position), and every label a translation catalog shows for
those items must normalize back to its key, so an operator whose translated
Preferences stored that label keeps their choice.
"""

import os
import xml.etree.ElementTree as ET

import pytest

from helpers.FormatHelper import FormatHelper
from helpers.PreferenceValues import PreferenceValues

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
_UI = os.path.join(_ROOT, 'resources', 'views', 'Preferences.ui')
_CATALOGS = [os.path.join(_ROOT, 'translations', f'app_{lang}.ts') for lang in ('en', 'es', 'it', 'nl')]

# combo name -> (stable keys in item order, normalizer)
_COMBOS = {
    'themeComboBox': (PreferenceValues.THEMES, PreferenceValues.normalize_theme),
    'positionFormatComboBox': (PreferenceValues.POSITION_FORMATS, PreferenceValues.normalize_position_format),
    'temperatureComboBox': (PreferenceValues.TEMPERATURE_UNITS, PreferenceValues.normalize_temperature_unit),
    'distanceComboBox': ((FormatHelper.DISTANCE_UNIT_METERS, FormatHelper.DISTANCE_UNIT_FEET),
                         FormatHelper.normalize_distance_unit),
}


def _ui_items():
    root = ET.parse(_UI).getroot()
    return {
        widget.get('name'): [item.find('property/string').text for item in widget.findall('item')]
        for widget in root.iter('widget') if widget.get('name') in _COMBOS
    }


def _catalog_translations(path, sources):
    """{source: translation} for the Preferences context's finished entries."""
    found = {}
    for context in ET.parse(path).getroot().iter('context'):
        if context.findtext('name') != 'Preferences':
            continue
        for message in context.iter('message'):
            source = message.findtext('source')
            translation = message.find('translation')
            if source in sources and translation.get('type') is None and translation.text:
                found[source] = translation.text
    return found


# ---------------------------------------------------------------------------
# Guards against drift
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('combo', sorted(_COMBOS))
def test_keys_follow_the_ui_item_order(combo):
    """The dialog attaches keys by item position; reordering the .ui must not
    silently swap what each label stores."""
    keys, _ = _COMBOS[combo]
    assert tuple(_ui_items()[combo]) == keys


@pytest.mark.parametrize('catalog', _CATALOGS, ids=os.path.basename)
@pytest.mark.parametrize('combo', sorted(_COMBOS))
def test_every_translated_label_reads_back_as_its_key(catalog, combo):
    keys, normalize = _COMBOS[combo]
    labels = _ui_items()[combo]
    translations = _catalog_translations(catalog, set(labels))

    for source, key in zip(labels, keys):
        if source in translations:
            assert normalize(translations[source]) == key, (os.path.basename(catalog), source, translations[source])


# ---------------------------------------------------------------------------
# Normalizers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('stored, key', [
    ('Light', 'Light'), ('Dark', 'Dark'), ('dark', 'Dark'), (' LIGHT ', 'Light'),
    ('Claro', 'Light'), ('Oscuro', 'Dark'),
    ('Chiaro', 'Light'), ('Scuro', 'Dark'),
    ('Licht', 'Light'), ('Donker', 'Dark'),
])
def test_theme_spellings(stored, key):
    assert PreferenceValues.normalize_theme(stored) == key


@pytest.mark.parametrize('stored, key', [
    ('Lat/Long - Decimal Degrees', PreferenceValues.POSITION_FORMAT_DECIMAL_DEGREES),
    ('Lat/Long - Degrees, Minutes, Seconds', PreferenceValues.POSITION_FORMAT_DMS),
    ('UTM', PreferenceValues.POSITION_FORMAT_UTM),
    ('lat/long -  decimal degrees', PreferenceValues.POSITION_FORMAT_DECIMAL_DEGREES),
    ('Lat/Lon - Grados decimales', PreferenceValues.POSITION_FORMAT_DECIMAL_DEGREES),
    ('Lat/Lon - Grados, minutos, segundos', PreferenceValues.POSITION_FORMAT_DMS),
    ('Lat/Long - Gradi Decimali', PreferenceValues.POSITION_FORMAT_DECIMAL_DEGREES),
    ('Lat/Long - Gradi, Minuti, Secondi', PreferenceValues.POSITION_FORMAT_DMS),
    ('Lat/Long - decimale graden', PreferenceValues.POSITION_FORMAT_DECIMAL_DEGREES),
    ('Lat/Long - graden, minuten, seconden', PreferenceValues.POSITION_FORMAT_DMS),
])
def test_position_format_spellings(stored, key):
    assert PreferenceValues.normalize_position_format(stored) == key


@pytest.mark.parametrize('stored, key', [
    ('Fahrenheit', 'Fahrenheit'), ('Celsius', 'Celsius'),
    ('fahrenheit', 'Fahrenheit'), ('F', 'Fahrenheit'), ('°C', 'Celsius'), ('c', 'Celsius'),
])
def test_temperature_unit_spellings(stored, key):
    assert PreferenceValues.normalize_temperature_unit(stored) == key


@pytest.mark.parametrize('normalize', [
    PreferenceValues.normalize_theme,
    PreferenceValues.normalize_position_format,
    PreferenceValues.normalize_temperature_unit,
])
@pytest.mark.parametrize('stored', [None, '', '   ', 42, 'Kelvin', 'MGRS', 'Sepia', b'Dark'])
def test_anything_else_is_not_a_key(normalize, stored):
    assert normalize(stored) is None


def test_defaults_are_keys():
    assert PreferenceValues.DEFAULT_THEME in PreferenceValues.THEMES
    assert PreferenceValues.DEFAULT_POSITION_FORMAT in PreferenceValues.POSITION_FORMATS
    assert PreferenceValues.DEFAULT_TEMPERATURE_UNIT in PreferenceValues.TEMPERATURE_UNITS
