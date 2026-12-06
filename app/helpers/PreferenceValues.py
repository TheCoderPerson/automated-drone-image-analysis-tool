"""Stable stored values for the Theme, PositionFormat and TemperatureUnit settings.

The Preferences dialog shows these choices with translated labels, and used to
store whichever label was on screen. Under a Spanish UI that saved "Oscuro" as
the theme and "Lat/Lon - Grados decimales" as the position format - values
nothing else in ADIAT recognises (choosing "Claro" even applied the dark
theme). The combos now carry these keys as item data and store the key; the
normalizers below read every spelling an earlier build may have stored so the
operator's choice survives the upgrade.

The alias tables list the es/it/nl labels from translations/app_*.ts;
test_preference_values.py fails if a catalog gains a label that is missing
here. DistanceUnit has the same treatment in FormatHelper.
"""


def _key(value):
    """Case- and whitespace-insensitive lookup key, or None for non-strings."""
    if not isinstance(value, str):
        return None
    return ' '.join(value.split()).casefold()


class PreferenceValues:
    """Stable keys, in the order Preferences.ui lists the items, and readers for stored values."""

    THEME_LIGHT = 'Light'
    THEME_DARK = 'Dark'
    THEMES = (THEME_LIGHT, THEME_DARK)
    DEFAULT_THEME = THEME_DARK

    POSITION_FORMAT_DECIMAL_DEGREES = 'Lat/Long - Decimal Degrees'
    POSITION_FORMAT_DMS = 'Lat/Long - Degrees, Minutes, Seconds'
    POSITION_FORMAT_UTM = 'UTM'
    POSITION_FORMATS = (POSITION_FORMAT_DECIMAL_DEGREES, POSITION_FORMAT_DMS, POSITION_FORMAT_UTM)
    DEFAULT_POSITION_FORMAT = POSITION_FORMAT_DECIMAL_DEGREES

    TEMPERATURE_FAHRENHEIT = 'Fahrenheit'
    TEMPERATURE_CELSIUS = 'Celsius'
    TEMPERATURE_UNITS = (TEMPERATURE_FAHRENHEIT, TEMPERATURE_CELSIUS)
    DEFAULT_TEMPERATURE_UNIT = TEMPERATURE_FAHRENHEIT

    _THEME_ALIASES = {
        'light': THEME_LIGHT, 'dark': THEME_DARK,
        'claro': THEME_LIGHT, 'oscuro': THEME_DARK,     # es
        'chiaro': THEME_LIGHT, 'scuro': THEME_DARK,     # it
        'licht': THEME_LIGHT, 'donker': THEME_DARK,     # nl
    }

    _POSITION_FORMAT_ALIASES = {
        _key(POSITION_FORMAT_DECIMAL_DEGREES): POSITION_FORMAT_DECIMAL_DEGREES,
        _key(POSITION_FORMAT_DMS): POSITION_FORMAT_DMS,
        _key(POSITION_FORMAT_UTM): POSITION_FORMAT_UTM,
        # es
        _key('Lat/Lon - Grados decimales'): POSITION_FORMAT_DECIMAL_DEGREES,
        _key('Lat/Lon - Grados, minutos, segundos'): POSITION_FORMAT_DMS,
        # it
        _key('Lat/Long - Gradi Decimali'): POSITION_FORMAT_DECIMAL_DEGREES,
        _key('Lat/Long - Gradi, Minuti, Secondi'): POSITION_FORMAT_DMS,
        # nl
        _key('Lat/Long - decimale graden'): POSITION_FORMAT_DECIMAL_DEGREES,
        _key('Lat/Long - graden, minuten, seconden'): POSITION_FORMAT_DMS,
    }

    _TEMPERATURE_UNIT_ALIASES = {
        'fahrenheit': TEMPERATURE_FAHRENHEIT, 'f': TEMPERATURE_FAHRENHEIT, '°f': TEMPERATURE_FAHRENHEIT,
        'celsius': TEMPERATURE_CELSIUS, 'c': TEMPERATURE_CELSIUS, '°c': TEMPERATURE_CELSIUS,
    }

    @staticmethod
    def normalize_theme(value):
        """The stable theme key for *value*, or None when it is not one."""
        return PreferenceValues._THEME_ALIASES.get(_key(value))

    @staticmethod
    def normalize_position_format(value):
        """The stable position-format key for *value*, or None when it is not one."""
        return PreferenceValues._POSITION_FORMAT_ALIASES.get(_key(value))

    @staticmethod
    def normalize_temperature_unit(value):
        """The stable temperature-unit key for *value*, or None when it is not one."""
        return PreferenceValues._TEMPERATURE_UNIT_ALIASES.get(_key(value))
